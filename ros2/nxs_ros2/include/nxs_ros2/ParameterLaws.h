// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

#include <functional>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

#include <redbrain/nxs/ConsumerSession.h>

namespace nxs_ros2 {

/// How long the node waits for the tool's set before it answers: a Python start on the Jetson takes seconds.
constexpr int64_t SET_BOUND_NS = 15000000000LL;
/// How long the node waits for the tool's describe: it reads the port's bus under its lock.
constexpr int64_t DESCRIBE_BOUND_NS = 30000000000LL;

/// How a commit of a row runs (`ParamKind`): in the running state, by a run of the configure, or at the stream gate.
enum class RowKind : uint8_t {
    APPLY,
    RUN,
    GATE,
};

/// The ROS 2 type a row is declared with.
enum class RowType : uint8_t {
    INTEGER,
    DOUBLE,
    BOOL,
    STRING,
};

/// A row's value as a parameter holds it, none where the document states none.
using RowValue = std::variant<std::monostate, int64_t, double, bool, std::string>;

/// The capture node's control a row stands on: its name as the tool spells it, and its unit's factor to the row's.
struct RowControl {
    std::string name;
    double factor;
};

/**
 * @brief   One entry of `report.rows` in a camera's node document
 *          (`nxs describe <port>/<link> --json`).
 *
 * @details `type` is the document's (`integer`, `double`, `bool`,
 *          `string`, `enum`), an enum of `off` and `on` read as a bool, and
 *          inferred from the values where the document names none.
 *          `minimum`, `maximum` and `step` are the row's range in effect
 *          and `values` an enum's names. `read_only` with its `reason` is a
 *          row no run sets. `note` is the tool's line for a set it refuses
 *          now. `control` is absent where no control stands on the row.
 */
struct Row {
    std::string name;
    RowKind kind;
    RowType type;
    std::string unit;
    std::optional<double> minimum;
    std::optional<double> maximum;
    std::optional<double> step;
    std::vector<std::string> values;
    RowValue value;
    bool read_only;
    std::string reason;
    std::string note;
    std::optional<RowControl> control;
};

/**
 * @brief   Read the rows of a camera's node document.
 * @param   document  The document as `nxs describe <port>/<link> --json` prints it.
 * @param   out       Receives the rows in the document's order; untouched on a refusal.
 * @param   error     Receives why the document gives no rows.
 * @return  true where the document reads and carries `report.rows`; an
 *          entry without a name is passed over, and a range widens to
 *          hold its row's value.
 */
bool parse_rows(std::string_view document, std::vector<Row> &out, std::string &error);

/// Whether the node declares `row`: a row with no value has nothing to show until the document reads one.
[[nodiscard]] bool declarable(const Row &row);

/**
 * @brief   The node's line after it declared a document's rows.
 * @details The counts, then the rows `declarable` passes over, each by
 *          name, in one clause.
 * @param   declared    The rows the node holds declared.
 * @param   rows        The document's rows.
 * @param   followed    The controls the rows follow.
 * @param   subscribed  The controls followed by their events.
 * @param   polled      The controls read each second.
 * @return  The line, `parameters: <declared> rows declared, ...`.
 */
std::string declared_line(size_t declared, const std::vector<Row> &rows, int followed, size_t subscribed,
                          size_t polled);

/**
 * @brief   Whether the node declares `row`'s range in its descriptor and
 *          tests a set against it.
 * @details rclcpp tests a declared range before the node's set callback,
 *          in its own words. A rate row (`fps`) declares none: the port's
 *          laws judge its rate, and the tool's refusal names the shape that
 *          takes a rate past a pair's ceiling.
 * @param   row  The row.
 * @return  true for a writable row with both ends that reads in no rate unit.
 */
[[nodiscard]] bool declares_range(const Row &row);

/**
 * @brief   A row's one line of description, as `ros2 param describe` shows it.
 * @details The name and its unit, then the range or the enum's names, then
 *          what stops a set: `read-only:` and its reason, the tool's note,
 *          `runs the configure again` for a RUN row, or that a set lasts
 *          until the next `nxs compose`.
 * @param   row  The row.
 * @return  The line.
 */
std::string row_description(const Row &row);

/**
 * @brief   A value as `nxs set` takes it: a whole number, a rate in its
 *          shortest form, an off/on row's name, a string as it is.
 * @param   row    The row the value is for.
 * @param   value  The value.
 * @return  The text after `<row>=`.
 */
std::string set_text(const Row &row, const RowValue &value);

/**
 * @brief   A control's value in its row's unit, through the row's factor.
 * @param   row  A row a control stands on.
 * @param   raw  The control's value.
 * @return  The row's value, rounded to a whole for an integer row; none for a row of no control or a string row.
 */
std::optional<RowValue> control_to_row(const Row &row, int64_t raw);

/**
 * @brief   A set's value in its row's type: a whole double for an integer
 *          row, a whole number for a double row.
 * @details A number past the range of a row that `declares_range` is
 *          refused in either type, `black_level takes 0..1023, not 5000`.
 *          rclcpp tests a declared range only for a set in the row's own
 *          type, and the tool's commit clamps a value to its bound. A rate
 *          goes to the tool's set, whose laws judge it.
 * @param   row    The row.
 * @param   value  The value the set carries, in the type it came in.
 * @param   why    Receives the refusal of a value the row does not take.
 * @return  The value in the row's type, none for a refusal.
 */
std::optional<RowValue> coerce_value(const Row &row, const RowValue &value, std::string &why);

/// A control's name as the tool spells it: `Frame Rate` is `frame_rate`.
std::string control_key(std::string_view name);

/// The value of `key`'s first line in a capture record's text, empty where none.
std::string record_key(std::string_view text, std::string_view key);

/// What the tool runs for: the tool's command, `--set-command`, and the link.
struct SetTarget {
    std::string tool;
    std::string port;
    std::string link;
};

/// The describe child's command line: `nxs describe <port>/<link> --json`.
std::vector<std::string> describe_argv(const SetTarget &target);

/// The file name of a link's capture record, `cam1-A`.
std::string record_name(const std::string &port, const std::string &link);

/**
 * @brief   A folder of the tool's state store: `capture`, which holds the
 *          links' capture records, or `sets`, which holds the logs of the
 *          tool's sets.
 * @param   name    The folder's name.
 * @param   system  The root that stands for `/var/lib/aliensense`.
 * @return  Its path, empty for a host with neither a shared store nor a home.
 */
std::string store_folder(const std::string &name, const char *system = nxs::cam::SYSTEM_STORE);

/// One run of the tool: its exit status and the lines it printed, its output and its errors together.
struct ToolRun {
    int status;
    std::vector<std::string> lines;
};

/**
 * @brief   Runs the tool as a child of the node, in a session of its own.
 */
class ToolI {
public:
    virtual ~ToolI() = default;

    /**
     * @brief   Run `argv` to its end.
     * @param   argv      The command line.
     * @param   bound_ns  How long to wait for its end.
     * @param   stop      Whether the node is ending, read while the run waits.
     * @param   out       Receives its exit and its lines.
     * @return  0, `-ETIMEDOUT` at the bound, `-ECANCELED` once `stop` says
     *          so, or the errno of the start; the child runs on past the
     *          last two.
     */
    virtual int run(const std::vector<std::string> &argv, int64_t bound_ns, const std::function<bool()> &stop,
                    ToolRun &out) = 0;

    /**
     * @brief   Run `argv` detached: its output lands in a file, so the node's end does not end it.
     * @return  As `run`.
     */
    virtual int run_detached(const std::vector<std::string> &argv, int64_t bound_ns,
                             const std::function<bool()> &stop, ToolRun &out) = 0;
};

/**
 * @brief   The pipe a tool's run prints into: both ends close on exec, and
 *          only the node's read end leaves blocking.
 * @details The child's stdout and stderr share the write end's flags through
 *          `dup2`. A write end that does not block fails a child's write past
 *          a full pipe, which Python raises as `BlockingIOError`.
 * @param   fds  Receives the read end, then the write end.
 * @return  0, or the negative errno of the pipe or its flags.
 */
int tool_pipe(int (&fds)[2]);

/// What a set answers: rclcpp's `SetParametersResult`.
struct SetAnswer {
    bool successful;
    std::string reason;
};

/**
 * @brief   One set of a writable row: the tool's `set` run as a child, its lines the answer.
 *
 * @details A read-only row and a RUN or GATE row other than `mode` are
 *          refused without a child. `mode` ends the node when the run takes
 *          it, so its child runs detached: the tool's end answers with its
 *          lines, and the node's end first answers success. Any other row,
 *          `fps` among them, runs `nxs <port>/<link> set <row>=<value>` to
 *          its end or the bound: a rate set counts the frames this node
 *          serves and ends no node. The tool's lines come back verbatim, its
 *          colour taken off.
 */
class RowSetter {
public:
    /**
     * @param   tool      Runs the tool.
     * @param   target    The tool's command and the link.
     * @param   bound_ns  How long a set waits for the tool.
     */
    RowSetter(ToolI &tool, SetTarget target, int64_t bound_ns);

    /**
     * @brief   Set `row` to `value`.
     * @param   row    The row as the node declared it.
     * @param   value  The value asked.
     * @param   stop   Whether the node is ending.
     * @return  The answer.
     */
    SetAnswer set(const Row &row, const RowValue &value, const std::function<bool()> &stop);

private:
    [[nodiscard]] std::string link() const;
    [[nodiscard]] SetAnswer answer(int rc, const ToolRun &run, const std::string &line) const;
    [[nodiscard]] SetAnswer answer_detached(int rc, const ToolRun &run, const std::string &line,
                                            const std::string &value) const;

    ToolI &_tool;
    SetTarget _target;
    int64_t _bound_ns;
};

/// What the mirror holds new since its last take: the rows whose values moved, and the rows to declare again.
struct MirrorChanges {
    std::vector<std::pair<std::string, RowValue> > values;
    std::vector<Row> redeclared;
};

/// A control's value and range, in the control's units.
struct ControlState {
    int64_t value;
    int64_t minimum;
    int64_t maximum;
    uint64_t step;
};

/**
 * @brief   The rows the node declared, and what moved in them since the
 *          last take: one thread writes the events, the tick takes them.
 *
 * @details A value that moves many times between two takes is taken once,
 *          at its last value, so a loop at frame rate costs one parameter
 *          event a second. A range a control's committer paints anew is a
 *          row to declare again with that range, and so is a value past
 *          the declared range, whose range widens to hold it: rclcpp
 *          refuses a value outside a declared range.
 */
class RowMirror {
public:
    /// Hold `rows` in place of the ones held, nothing moved.
    void replace(std::vector<Row> rows);

    /**
     * @brief   A control's state as its node holds it now.
     * @param   control  The control's name as the tool spells it.
     * @param   state    Its value and its range.
     * @param   ranged   Whether the range may have moved.
     */
    void control(const std::string &control, const ControlState &state, bool ranged);

    /**
     * @brief   A set the camera took.
     * @details rclcpp commits the parameter in the type the set came in. A
     *          set in another type than the row's, `fps 20` for a double
     *          row, is a moved row: the next take publishes the value in the
     *          row's type.
     * @param   name   The row.
     * @param   asked  The value as the set carried it.
     * @param   taken  The value the tool set, in the row's type (`coerce_value`).
     */
    void took(std::string_view name, const RowValue &asked, const RowValue &taken);

    /// What moved since the last take; the next take starts empty.
    MirrorChanges take_changed();

    /// The row of `name`, none where no row has it.
    [[nodiscard]] std::optional<Row> row(std::string_view name) const;

    /// Every row held.
    [[nodiscard]] std::vector<Row> rows() const;

private:
    mutable std::mutex _mutex;
    std::vector<Row> _rows;
    std::vector<bool> _moved;
    std::vector<bool> _ranged;
};

/**
 * @brief   The refusal of a parameter batch that sets the camera's rows
 *          more than once, empty for a batch that sets one camera row once
 *          or none.
 * @details The tool sets one row a run and the camera keeps each row it
 *          takes, so a batch of rows could neither commit whole nor be
 *          refused whole. A row named twice is refused for the same reason,
 *          `gain is set twice in one batch`. rclcpp hands an atomic set in
 *          one batch.
 * @param   target  The link.
 * @param   mirror  The camera's rows.
 * @param   names   The batch's parameter names, in its order.
 * @return  The refusal, or empty.
 */
std::string batch_refusal(const SetTarget &target, const RowMirror &mirror, const std::vector<std::string> &names);

/**
 * @brief   The node's warning for a moved value rclcpp refused to publish.
 * @details The parameter keeps the value it holds, and the node records
 *          that value as declared, so the next describe that reads another
 *          value declares the row again.
 * @param   row     The row as the node declared it.
 * @param   value   The value the node published.
 * @param   reason  rclcpp's reason.
 * @return  The line, `parameters: <row>=<value> is not published (<reason>); ...`.
 */
std::string republish_refusal(const Row &row, const RowValue &value, const std::string &reason);

/**
 * @brief   The subdevice node a link's controls live on, which a test replaces.
 */
class ControlSourceI {
public:
    virtual ~ControlSourceI() = default;

    /// The id of the control the tool spells `key`: 0, or `-ENOENT`.
    virtual int find(const std::string &key, uint32_t &id) = 0;

    /// Subscribe to the control's events: 0, or the node's negative errno.
    virtual int subscribe(uint32_t id) = 0;

    /// The control's value and range now, a control get and no bus read: 0, or a negative errno.
    virtual int get(uint32_t id, ControlState &out) = 0;
};

/**
 * @brief   The controls the rows stand on, followed by their events, or
 *          read on the node's tick where the node refuses the subscription.
 */
class ControlFollower {
public:
    ControlFollower(ControlSourceI &source, RowMirror &mirror) : _source(source), _mirror(mirror) {
    }

    /**
     * @brief   Find each control a row of the mirror stands on, and subscribe to it.
     * @return  The controls found.
     */
    int open();

    /**
     * @brief   One event of the node's.
     * @param   id      The control.
     * @param   state   Its value and range as the event carries them.
     * @param   ranged  Whether the event says the range moved.
     */
    void event(uint32_t id, const ControlState &state, bool ranged);

    /// The tick: one read of each control the node refused a subscription for; a range it repaints is a range event.
    void tick();

    /// The controls whose events are followed.
    [[nodiscard]] size_t subscribed() const;

    /// The controls read on the tick.
    [[nodiscard]] size_t polled() const;

private:
    /// A control found for a row: whether its events are followed, and what the tick read last.
    struct Bound {
        uint32_t id;
        std::string control;
        bool subscribed;
        std::optional<ControlState> last;
    };

    ControlSourceI &_source;
    RowMirror &_mirror;
    std::vector<Bound> _bound;
};

/**
 * @brief   The tool's output as lines: its colour taken off, each line's
 *          trailing space and the trailing empty lines dropped.
 * @param   output  The output.
 * @return  The lines.
 */
std::vector<std::string> tool_lines(std::string_view output);

} // namespace nxs_ros2
