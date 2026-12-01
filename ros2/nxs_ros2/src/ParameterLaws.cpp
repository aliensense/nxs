// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/ParameterLaws.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <algorithm>

#include "nxs_ros2/Json.h"

namespace nxs_ros2 {

namespace {

constexpr int64_t NS_PER_S = 1000000000LL;
constexpr const char *HOST_STATE = "/var/lib/aliensense/cam";
/// The unit a link's rate row reads in: the port's laws judge its range, which the row's ends do not hold.
constexpr const char *RATE_UNIT = "fps";

bool same_word(const std::string_view a, const std::string_view b) {
    if (a.size() != b.size()) {
        return false;
    }
    for (size_t i = 0; i < a.size(); i++) {
        const char x = (a[i] >= 'A' && a[i] <= 'Z') ? static_cast<char>(a[i] - 'A' + 'a') : a[i];
        if (x != b[i]) {
            return false;
        }
    }

    return true;
}

bool is_letter(const char c) {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z');
}

std::string text_of(const Json *const value) {
    return value != nullptr && value->kind() == Json::Kind::STRING ? value->text() : std::string();
}

std::optional<double> number_of(const Json *const value) {
    if (value == nullptr || value->kind() != Json::Kind::NUMBER) {
        return std::nullopt;
    }

    return value->number();
}

bool is_off_on(const std::vector<std::string> &values) {
    return values.size() == 2 && values[0] == "off" && values[1] == "on";
}

/// A number in its shortest form: `20`, `77.17`.
std::string number_text(const double value) {
    char text[32];
    snprintf(text, sizeof(text), "%.10g", value);

    return text;
}

RowKind kind_of(const std::string &word) {
    if (same_word(word, "run")) {
        return RowKind::RUN;
    }
    if (same_word(word, "gate")) {
        return RowKind::GATE;
    }

    return RowKind::APPLY;
}

/// The type the document names, else the one its values and range imply.
RowType type_of(const Json &entry, const std::vector<std::string> &values) {
    const std::string word = text_of(entry.find("type"));
    if (same_word(word, "integer") || same_word(word, "int")) {
        return RowType::INTEGER;
    }
    if (same_word(word, "double") || same_word(word, "float") || same_word(word, "number")) {
        return RowType::DOUBLE;
    }
    if (same_word(word, "bool") || same_word(word, "boolean") || is_off_on(values)) {
        return RowType::BOOL;
    }
    if (same_word(word, "string") || same_word(word, "enum") || !values.empty()) {
        return RowType::STRING;
    }
    const Json *const value = entry.find("value");
    if (value != nullptr && value->kind() == Json::Kind::STRING) {
        return RowType::STRING;
    }
    if (value != nullptr && value->kind() == Json::Kind::BOOL) {
        return RowType::BOOL;
    }
    for (const char *const key: {"value", "minimum", "maximum", "step"}) {
        if (const Json *const number = entry.find(key);
            number != nullptr && number->kind() == Json::Kind::NUMBER && !number->is_whole()) {
            return RowType::DOUBLE;
        }
    }

    return RowType::INTEGER;
}

RowValue value_of(const Json *const value, const RowType type) {
    if (value == nullptr) {
        return {};
    }
    switch (type) {
    case RowType::INTEGER:
        if (value->kind() == Json::Kind::NUMBER) {
            return value->is_whole() ? value->whole() : static_cast<int64_t>(llround(value->number()));
        }
        break;
    case RowType::DOUBLE:
        if (value->kind() == Json::Kind::NUMBER) {
            return value->number();
        }
        break;
    case RowType::BOOL:
        if (value->kind() == Json::Kind::BOOL) {
            return value->boolean();
        }
        if (value->kind() == Json::Kind::STRING) {
            return value->text() == "on";
        }
        break;
    case RowType::STRING:
        if (value->kind() == Json::Kind::STRING) {
            return value->text();
        }
        break;
    }

    return {};
}

std::optional<RowControl> control_of(const Json *const control) {
    if (control == nullptr || control->kind() != Json::Kind::OBJECT) {
        return std::nullopt;
    }
    const std::string name = text_of(control->find("name"));
    const std::optional<double> factor = number_of(control->find("factor"));
    if (name.empty() || !factor.has_value() || *factor == 0.0) {
        return std::nullopt;
    }

    return RowControl{.name = control_key(name), .factor = *factor};
}

std::optional<Row> row_of(const Json &entry) {
    const std::string name = text_of(entry.find("name"));
    if (entry.kind() != Json::Kind::OBJECT || name.empty()) {
        return std::nullopt;
    }
    std::vector<std::string> values;
    if (const Json *const names = entry.find("values"); names != nullptr) {
        for (const Json &item: names->items()) {
            if (item.kind() == Json::Kind::STRING) {
                values.push_back(item.text());
            }
        }
    }
    const RowType type = type_of(entry, values);
    const Json *const read_only = entry.find("read_only");

    return Row{.name = name,
               .kind = kind_of(text_of(entry.find("kind"))),
               .type = type,
               .unit = text_of(entry.find("unit")),
               .minimum = number_of(entry.find("minimum")),
               .maximum = number_of(entry.find("maximum")),
               .step = number_of(entry.find("step")),
               .values = std::move(values),
               .value = value_of(entry.find("value"), type),
               .read_only = read_only != nullptr && read_only->boolean(),
               .reason = text_of(entry.find("reason")),
               .note = text_of(entry.find("note")),
               .control = control_of(entry.find("control"))};
}

std::string joined(const std::vector<std::string> &lines) {
    std::string out;
    for (const std::string &line: lines) {
        if (!out.empty()) {
            out += '\n';
        }
        out += line;
    }

    return out;
}

/// A row's range scaled from a control's, in the row's unit and type.
void scale_range(Row &row, const ControlState &state) {
    const double factor = row.control->factor;
    double low = static_cast<double>(state.minimum) * factor;
    double high = static_cast<double>(state.maximum) * factor;
    if (low > high) {
        std::swap(low, high);
    }
    double step = static_cast<double>(state.step) * fabs(factor);
    if (row.type == RowType::INTEGER) {
        low = static_cast<double>(llround(low));
        high = static_cast<double>(llround(high));
        step = static_cast<double>(llround(step));
    }
    row.minimum = low;
    row.maximum = high;
    row.step = step;
}

/// A number's value as a double, none for a bool, a name or no value.
std::optional<double> numeric(const RowValue &value) {
    if (const auto *const whole = std::get_if<int64_t>(&value)) {
        return static_cast<double>(*whole);
    }
    if (const auto *const number = std::get_if<double>(&value)) {
        return *number;
    }

    return std::nullopt;
}

/// Widen a row's range to hold its value: rclcpp refuses a value outside a declared range. True where it moved.
bool hold_value(Row &row) {
    const std::optional<double> held = numeric(row.value);
    if (!held.has_value()) {
        return false;
    }
    const double value = *held;
    bool moved = false;
    if (row.minimum.has_value() && value < *row.minimum) {
        row.minimum = value;
        moved = true;
    }
    if (row.maximum.has_value() && value > *row.maximum) {
        row.maximum = value;
        moved = true;
    }

    return moved;
}

} // namespace

bool parse_rows(const std::string_view document, std::vector<Row> &out, std::string &error) {
    Json doc;
    if (std::string why; !Json::parse(document, doc, why)) {
        error = "the document does not read: " + why;
        return false;
    }
    const Json *const report = doc.find("report");
    const Json *const entries = report != nullptr ? report->find("rows") : nullptr;
    if (entries == nullptr || entries->kind() != Json::Kind::ARRAY) {
        error = "the document carries no report.rows";
        return false;
    }
    std::vector<Row> rows;
    for (const Json &entry: entries->items()) {
        if (std::optional<Row> row = row_of(entry); row.has_value()) {
            hold_value(*row);
            rows.push_back(std::move(*row));
        }
    }
    out = std::move(rows);

    return true;
}

bool declarable(const Row &row) {
    return !std::holds_alternative<std::monostate>(row.value);
}

bool declares_range(const Row &row) {
    return row.minimum.has_value() && row.maximum.has_value() && !row.read_only && row.unit != RATE_UNIT;
}

std::string declared_line(const size_t declared, const std::vector<Row> &rows, const int followed,
                          const size_t subscribed, const size_t polled) {
    std::string line = "parameters: " + std::to_string(declared) + " rows declared, " + std::to_string(followed)
                       + " controls followed, " + std::to_string(subscribed) + " by their events and "
                       + std::to_string(polled) + " read each second";
    std::vector<std::string> bare;
    for (const Row &row: rows) {
        if (!declarable(row)) {
            bare.push_back(row.name);
        }
    }
    if (bare.empty()) {
        return line;
    }
    std::string names = bare.front();
    for (size_t i = 1; i < bare.size(); i++) {
        names += (i + 1 == bare.size() ? " and " : ", ") + bare[i];
    }

    return line + "; " + names
           + (bare.size() == 1 ? " has no value, so it is not declared" : " have no value, so they are not declared");
}

std::string row_description(const Row &row) {
    std::string out = row.name;
    if (!row.unit.empty()) {
        out += " in " + row.unit;
    }
    if (row.read_only) {
        return out + "; read-only: " + (row.reason.empty() ? "no run sets it" : row.reason);
    }
    if (row.minimum.has_value() && row.maximum.has_value()) {
        out += "; " + number_text(*row.minimum) + ".." + number_text(*row.maximum);
    } else if (!row.values.empty() && row.type == RowType::STRING) {
        out += "; one of " + row.values[0];
        for (size_t i = 1; i < row.values.size(); i++) {
            out += ", " + row.values[i];
        }
    }
    if (!row.note.empty()) {
        return out + "; " + row.note;
    }
    if (row.kind != RowKind::APPLY) {
        return out + "; runs the configure again";
    }

    return out + "; a set lasts until the next nxs compose";
}

std::string set_text(const Row &row, const RowValue &value) {
    if (const auto *const whole = std::get_if<int64_t>(&value)) {
        return std::to_string(*whole);
    }
    if (const auto *const number = std::get_if<double>(&value)) {
        return number_text(*number);
    }
    if (const auto *const on = std::get_if<bool>(&value)) {
        if (is_off_on(row.values)) {
            return row.values[*on ? 1 : 0];
        }
        return *on ? "1" : "0";
    }
    if (const auto *const text = std::get_if<std::string>(&value)) {
        return *text;
    }

    return "";
}

std::optional<RowValue> control_to_row(const Row &row, const int64_t raw) {
    if (!row.control.has_value()) {
        return std::nullopt;
    }
    const double scaled = static_cast<double>(raw) * row.control->factor;
    switch (row.type) {
    case RowType::INTEGER: return RowValue(static_cast<int64_t>(llround(scaled)));
    case RowType::DOUBLE: return RowValue(scaled);
    case RowType::BOOL: return RowValue(raw != 0);
    case RowType::STRING: return std::nullopt;
    }

    return std::nullopt;
}

std::optional<RowValue> coerce_value(const Row &row, const RowValue &value, std::string &why) {
    const auto *const whole = std::get_if<int64_t>(&value);
    const auto *const number = std::get_if<double>(&value);
    const auto refuse = [&row, &value, &why](const std::string &takes) {
        why = row.name + " takes " + takes + ", not " + set_text(row, value);
        return std::nullopt;
    };
    // The declared range, tested here for either type: rclcpp tests it only for a set in the row's own type.
    const auto ranged = [&row, &refuse](const RowValue &coerced) -> std::optional<RowValue> {
        const double at = *numeric(coerced);
        if (declares_range(row) && (at < *row.minimum || at > *row.maximum)) {
            return refuse(number_text(*row.minimum) + ".." + number_text(*row.maximum));
        }
        return coerced;
    };
    switch (row.type) {
    case RowType::INTEGER:
        if (whole != nullptr) {
            return ranged(value);
        }
        if (number != nullptr && *number == floor(*number) && fabs(*number) < 9.0e18) {
            return ranged(RowValue(static_cast<int64_t>(*number)));
        }
        return refuse("a whole number");
    case RowType::DOUBLE:
        if (number != nullptr) {
            return ranged(value);
        }
        if (whole != nullptr) {
            return ranged(RowValue(static_cast<double>(*whole)));
        }
        return refuse("a number");
    case RowType::BOOL:
        if (std::holds_alternative<bool>(value)) {
            return value;
        }
        return refuse("true or false");
    case RowType::STRING:
        if (std::holds_alternative<std::string>(value)) {
            return value;
        }
        return refuse("a name");
    }

    return refuse("a value");
}

std::string control_key(const std::string_view name) {
    size_t begin = 0;
    size_t end = name.size();
    while (begin < end && name[begin] == ' ') {
        begin++;
    }
    while (end > begin && name[end - 1] == ' ') {
        end--;
    }
    std::string key;
    for (size_t i = begin; i < end; i++) {
        const char c = name[i];
        key += c == ' ' ? '_' : (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c;
    }

    return key;
}

std::string record_key(const std::string_view text, const std::string_view key) {
    for (size_t at = 0; at < text.size();) {
        const size_t end = std::min(text.find('\n', at), text.size());
        const std::string_view line = text.substr(at, end - at);
        if (line.size() > key.size() && line.substr(0, key.size()) == key && line[key.size()] == '=') {
            return std::string(line.substr(key.size() + 1));
        }
        at = end + 1;
    }

    return "";
}

std::vector<std::string> describe_argv(const SetTarget &target) {
    return {target.tool, "describe", target.port + "/" + target.link, "--json"};
}

std::string record_name(const std::string &port, const std::string &link) {
    return port + "-" + link;
}

std::vector<std::string> capture_dirs(const std::string &xdg_state_home, const std::string &home) {
    std::vector<std::string> dirs = {std::string(HOST_STATE) + "/capture"};
    if (!xdg_state_home.empty()) {
        dirs.push_back(xdg_state_home + "/nxs/capture");
    } else if (!home.empty()) {
        dirs.push_back(home + "/.local/state/nxs/capture");
    }

    return dirs;
}

std::vector<std::string> tool_lines(const std::string_view output) {
    std::vector<std::string> lines;
    std::string line;
    const auto end_line = [&lines, &line] {
        while (!line.empty() && (line.back() == ' ' || line.back() == '\t' || line.back() == '\r')) {
            line.pop_back();
        }
        lines.push_back(std::move(line));
        line.clear();
    };
    for (size_t i = 0; i < output.size(); i++) {
        const char c = output[i];
        if (c == '\x1b' && i + 1 < output.size() && output[i + 1] == '[') {
            // A colour sequence: ESC [ parameters, ended by a letter.
            i += 2;
            while (i < output.size() && !is_letter(output[i])) {
                i++;
            }
            continue;
        }
        if (c == '\n') {
            end_line();
        } else {
            line += c;
        }
    }
    if (!line.empty()) {
        end_line();
    }
    while (!lines.empty() && lines.back().empty()) {
        lines.pop_back();
    }

    return lines;
}

int tool_pipe(int (&fds)[2]) {
    if (pipe(fds) != 0) {
        return -errno;
    }
    // Close-on-exec a moment after the pipe leaks no end: a tool's child closes every descriptor past stderr.
    const bool set = fcntl(fds[0], F_SETFD, FD_CLOEXEC) == 0 && fcntl(fds[1], F_SETFD, FD_CLOEXEC) == 0
                     && fcntl(fds[0], F_SETFL, fcntl(fds[0], F_GETFL) | O_NONBLOCK) == 0;
    if (!set) {
        const int rc = -errno;
        ::close(fds[0]);
        ::close(fds[1]);
        return rc;
    }

    return 0;
}

RowSetter::RowSetter(ToolI &tool, SetTarget target, const int64_t bound_ns)
    : _tool(tool)
      , _target(std::move(target))
      , _bound_ns(bound_ns) {
}

std::string RowSetter::link() const {
    return _target.port + "/" + _target.link;
}

SetAnswer RowSetter::set(const Row &row, const RowValue &value, const std::function<bool()> &stop) {
    const std::string text = set_text(row, value);
    const std::string line = "nxs " + link() + " set " + row.name + "=" + text;
    if (row.read_only) {
        return {.successful = false,
                .reason = link() + ": " + row.name + " is read-only: "
                          + (row.reason.empty() ? "no run sets it" : row.reason)};
    }
    const std::vector<std::string> argv = {_target.tool, link(), "set", row.name + "=" + text};
    ToolRun run{.status = 0, .lines = {}};
    if (row.name == "mode") {
        return answer_detached(_tool.run_detached(argv, _bound_ns, stop, run), run, line, text);
    }
    if (row.kind != RowKind::APPLY) {
        const char *const what = row.kind == RowKind::GATE ? "parks or starts the stream" : "runs the configure again";
        return {.successful = false,
                .reason = link() + ": " + row.name + " " + what + ", so this node does not set it: " + line};
    }

    return answer(_tool.run(argv, _bound_ns, stop, run), run, line);
}

SetAnswer RowSetter::answer(const int rc, const ToolRun &run, const std::string &line) const {
    const std::string lines = joined(tool_lines(joined(run.lines)));
    if (rc == -ETIMEDOUT) {
        return {.successful = false,
                .reason = link() + ": " + line + " did not answer within " + std::to_string(_bound_ns / NS_PER_S)
                          + " s; it may still land, and the parameter follows the camera"};
    }
    if (rc == -ECANCELED) {
        return {.successful = false, .reason = link() + ": the camera node ends while " + line + " runs"};
    }
    if (rc < 0) {
        return {.successful = false,
                .reason = link() + ": " + _target.tool + " did not start (" + strerror(-rc)
                          + "); the node's --set-command names the nxs tool"};
    }
    if (lines.empty()) {
        return {.successful = run.status == 0,
                .reason = run.status == 0 ? std::string()
                                          : link() + ": " + line + " exited " + std::to_string(run.status)
                                                + " and printed nothing"};
    }

    return {.successful = run.status == 0, .reason = lines};
}

SetAnswer RowSetter::answer_detached(const int rc, const ToolRun &run, const std::string &line,
                                     const std::string &value) const {
    if (rc == -ECANCELED) {
        // The bring-up held the port, and its starter ends this node: the set is taken.
        return {.successful = true,
                .reason = link() + ": the port's bring-up runs mode=" + value
                          + "; this camera node ends, and the next one declares the new mode"};
    }
    if (rc == -ETIMEDOUT) {
        return {.successful = false,
                .reason = link() + ": " + line + " runs on past " + std::to_string(_bound_ns / NS_PER_S)
                          + " s; nxs describe " + link() + " shows the mode it leaves"};
    }

    return answer(rc, run, line);
}

void RowMirror::replace(std::vector<Row> rows) {
    const std::lock_guard<std::mutex> lock(_mutex);
    _rows = std::move(rows);
    _moved.assign(_rows.size(), false);
    _ranged.assign(_rows.size(), false);
}

void RowMirror::control(const std::string &control, const ControlState &state, const bool ranged) {
    const std::lock_guard<std::mutex> lock(_mutex);
    for (size_t i = 0; i < _rows.size(); i++) {
        Row &row = _rows[i];
        if (!row.control.has_value() || row.control->name != control) {
            continue;
        }
        if (ranged) {
            Row scaled = row;
            scale_range(scaled, state);
            if (scaled.minimum != row.minimum || scaled.maximum != row.maximum || scaled.step != row.step) {
                row.minimum = scaled.minimum;
                row.maximum = scaled.maximum;
                row.step = scaled.step;
                _ranged[i] = true;
            }
        }
        if (const std::optional<RowValue> value = control_to_row(row, state.value);
            value.has_value() && *value != row.value) {
            row.value = *value;
            _moved[i] = true;
        }
        // A range that moves can leave out the value the row holds, as a value that moves can leave its range.
        _ranged[i] = hold_value(row) || _ranged[i];
    }
}

void RowMirror::took(const std::string_view name, const RowValue &asked, const RowValue &taken) {
    if (asked.index() == taken.index()) {
        return;
    }
    const std::lock_guard<std::mutex> lock(_mutex);
    for (size_t i = 0; i < _rows.size(); i++) {
        if (_rows[i].name == name) {
            _rows[i].value = taken;
            _moved[i] = true;
        }
    }
}

MirrorChanges RowMirror::take_changed() {
    const std::lock_guard<std::mutex> lock(_mutex);
    MirrorChanges changes;
    for (size_t i = 0; i < _rows.size(); i++) {
        // A row declared again carries its value: it is published once, by the declaration.
        if (_ranged[i]) {
            changes.redeclared.push_back(_rows[i]);
        } else if (_moved[i]) {
            changes.values.emplace_back(_rows[i].name, _rows[i].value);
        }
        _moved[i] = false;
        _ranged[i] = false;
    }

    return changes;
}

std::optional<Row> RowMirror::row(const std::string_view name) const {
    const std::lock_guard<std::mutex> lock(_mutex);
    for (const Row &row: _rows) {
        if (row.name == name) {
            return row;
        }
    }

    return std::nullopt;
}

std::vector<Row> RowMirror::rows() const {
    const std::lock_guard<std::mutex> lock(_mutex);

    return _rows;
}

std::string batch_refusal(const SetTarget &target, const RowMirror &mirror, const std::vector<std::string> &names) {
    std::vector<std::string> rows;
    size_t entries = 0;
    for (const std::string &name: names) {
        if (mirror.row(name).has_value()) {
            entries++;
            if (std::find(rows.begin(), rows.end(), name) == rows.end()) {
                rows.push_back(name);
            }
        }
    }
    if (entries < 2) {
        return {};
    }
    const std::string link = target.port + "/" + target.link + ": ";
    const char *const keeps = ": the camera keeps each row it takes";
    if (rows.size() == 1) {
        const std::string times = entries == 2 ? "twice" : std::to_string(entries) + " times";
        return link + rows.front() + " is set " + times + " in one batch" + keeps;
    }
    std::string listed = rows.front();
    for (size_t i = 1; i < rows.size(); i++) {
        listed += (i + 1 == rows.size() ? " and " : ", ") + rows[i];
    }

    return link + "set " + listed + " one at a time" + keeps;
}

std::string republish_refusal(const Row &row, const RowValue &value, const std::string &reason) {
    return "parameters: " + row.name + "=" + set_text(row, value) + " is not published (" + reason
           + "); the parameter holds its value until the next describe";
}

int ControlFollower::open() {
    _bound.clear();
    for (const Row &row: _mirror.rows()) {
        if (!row.control.has_value()) {
            continue;
        }
        uint32_t id = 0;
        if (_source.find(row.control->name, id) != 0) {
            continue;
        }
        _bound.push_back(
            {.id = id, .control = row.control->name, .subscribed = _source.subscribe(id) == 0, .last = {}});
    }

    return static_cast<int>(_bound.size());
}

void ControlFollower::event(const uint32_t id, const ControlState &state, const bool ranged) {
    for (const Bound &bound: _bound) {
        if (bound.id == id) {
            _mirror.control(bound.control, state, ranged);
        }
    }
}

void ControlFollower::tick() {
    for (Bound &bound: _bound) {
        if (bound.subscribed) {
            continue;
        }
        ControlState state{};
        // A read that fails leaves the row as it stood; the next tick reads it again.
        if (_source.get(bound.id, state) != 0) {
            continue;
        }
        // A range that moved since the last read is a painted one; the first read is the baseline.
        const bool ranged = bound.last.has_value()
                            && (bound.last->minimum != state.minimum || bound.last->maximum != state.maximum
                                || bound.last->step != state.step);
        bound.last = state;
        _mirror.control(bound.control, state, ranged);
    }
}

size_t ControlFollower::subscribed() const {
    size_t n = 0;
    for (const Bound &bound: _bound) {
        n += bound.subscribed ? 1 : 0;
    }

    return n;
}

size_t ControlFollower::polled() const {
    return _bound.size() - subscribed();
}

} // namespace nxs_ros2
