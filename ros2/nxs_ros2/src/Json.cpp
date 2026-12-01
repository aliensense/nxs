// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#include "nxs_ros2/Json.h"

#include <errno.h>
#include <stdlib.h>

namespace nxs_ros2 {

namespace {

/// How deep arrays and objects may nest: a document past it is refused, never a stack past its end.
constexpr int MAX_DEPTH = 64;

} // namespace

/**
 * @brief   A recursive reader over one document's text, at one offset.
 */
class JsonReader {
public:
    explicit JsonReader(const std::string_view text) : _text(text) {
    }

    bool document(Json &out, std::string &error) {
        if (!value(out, 0)) {
            error = _error;
            return false;
        }
        skip_space();
        if (_at != _text.size()) {
            error = "text past the document's end at offset " + std::to_string(_at);
            return false;
        }

        return true;
    }

private:
    bool fail(const std::string &why) {
        if (_error.empty()) {
            _error = why + " at offset " + std::to_string(_at);
        }

        return false;
    }

    void skip_space() {
        while (_at < _text.size()
               && (_text[_at] == ' ' || _text[_at] == '\t' || _text[_at] == '\n' || _text[_at] == '\r')) {
            _at++;
        }
    }

    bool word(const std::string_view expected) {
        if (_text.substr(_at, expected.size()) != expected) {
            return fail("an unknown word");
        }
        _at += expected.size();

        return true;
    }

    bool value(Json &out, const int depth) {
        if (depth > MAX_DEPTH) {
            return fail("nesting past " + std::to_string(MAX_DEPTH));
        }
        skip_space();
        if (_at >= _text.size()) {
            return fail("no value");
        }
        switch (_text[_at]) {
        case '{': return object(out, depth);
        case '[': return array(out, depth);
        case '"':
            out._kind = Json::Kind::STRING;
            return string(out._text);
        case 't':
            out._kind = Json::Kind::BOOL;
            out._boolean = true;
            return word("true");
        case 'f':
            out._kind = Json::Kind::BOOL;
            return word("false");
        case 'n':
            out._kind = Json::Kind::NUL;
            return word("null");
        default: return number(out);
        }
    }

    bool object(Json &out, const int depth) {
        out._kind = Json::Kind::OBJECT;
        _at++;
        skip_space();
        if (_at < _text.size() && _text[_at] == '}') {
            _at++;
            return true;
        }
        while (true) {
            skip_space();
            std::string key;
            if (_at >= _text.size() || _text[_at] != '"' || !string(key)) {
                return fail("an object member without its key");
            }
            skip_space();
            if (_at >= _text.size() || _text[_at] != ':') {
                return fail("a key without its colon");
            }
            _at++;
            Json member;
            if (!value(member, depth + 1)) {
                return false;
            }
            out._keys.push_back(std::move(key));
            out._items.push_back(std::move(member));
            skip_space();
            if (_at < _text.size() && _text[_at] == ',') {
                _at++;
                continue;
            }
            if (_at < _text.size() && _text[_at] == '}') {
                _at++;
                return true;
            }

            return fail("an object without its end");
        }
    }

    bool array(Json &out, const int depth) {
        out._kind = Json::Kind::ARRAY;
        _at++;
        skip_space();
        if (_at < _text.size() && _text[_at] == ']') {
            _at++;
            return true;
        }
        while (true) {
            Json item;
            if (!value(item, depth + 1)) {
                return false;
            }
            out._items.push_back(std::move(item));
            skip_space();
            if (_at < _text.size() && _text[_at] == ',') {
                _at++;
                continue;
            }
            if (_at < _text.size() && _text[_at] == ']') {
                _at++;
                return true;
            }

            return fail("an array without its end");
        }
    }

    bool hex4(uint32_t &out) {
        if (_at + 4 > _text.size()) {
            return fail("a short \\u escape");
        }
        out = 0;
        for (int i = 0; i < 4; i++) {
            const char c = _text[_at++];
            out <<= 4;
            if (c >= '0' && c <= '9') {
                out |= static_cast<uint32_t>(c - '0');
            } else if (c >= 'a' && c <= 'f') {
                out |= static_cast<uint32_t>(c - 'a' + 10);
            } else if (c >= 'A' && c <= 'F') {
                out |= static_cast<uint32_t>(c - 'A' + 10);
            } else {
                return fail("a \\u escape that is not hex");
            }
        }

        return true;
    }

    static void put_utf8(std::string &out, const uint32_t code) {
        if (code < 0x80) {
            out += static_cast<char>(code);
        } else if (code < 0x800) {
            out += static_cast<char>(0xC0 | (code >> 6));
            out += static_cast<char>(0x80 | (code & 0x3F));
        } else if (code < 0x10000) {
            out += static_cast<char>(0xE0 | (code >> 12));
            out += static_cast<char>(0x80 | ((code >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (code & 0x3F));
        } else {
            out += static_cast<char>(0xF0 | (code >> 18));
            out += static_cast<char>(0x80 | ((code >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((code >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (code & 0x3F));
        }
    }

    bool escape(std::string &out) {
        if (_at >= _text.size()) {
            return fail("a string without its end");
        }
        const char c = _text[_at++];
        switch (c) {
        case '"': out += '"'; break;
        case '\\': out += '\\'; break;
        case '/': out += '/'; break;
        case 'b': out += '\b'; break;
        case 'f': out += '\f'; break;
        case 'n': out += '\n'; break;
        case 'r': out += '\r'; break;
        case 't': out += '\t'; break;
        case 'u': {
            uint32_t code = 0;
            if (!hex4(code)) {
                return false;
            }
            // A surrogate pair is one code point past the basic plane.
            if (code >= 0xD800 && code < 0xDC00 && _text.substr(_at, 2) == "\\u") {
                _at += 2;
                uint32_t low = 0;
                if (!hex4(low) || low < 0xDC00 || low >= 0xE000) {
                    return fail("a surrogate without its low half");
                }
                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00);
            }
            put_utf8(out, code);
            break;
        }
        default: return fail("an unknown escape");
        }

        return true;
    }

    bool string(std::string &out) {
        _at++;
        while (_at < _text.size()) {
            const char c = _text[_at];
            if (c == '"') {
                _at++;
                return true;
            }
            if (static_cast<unsigned char>(c) < 0x20) {
                return fail("a control character in a string");
            }
            _at++;
            if (c != '\\') {
                out += c;
            } else if (!escape(out)) {
                return false;
            }
        }

        return fail("a string without its end");
    }

    bool number(Json &out) {
        const size_t start = _at;
        bool whole = true;
        if (_at < _text.size() && _text[_at] == '-') {
            _at++;
        }
        const size_t digits = _at;
        while (_at < _text.size() && _text[_at] >= '0' && _text[_at] <= '9') {
            _at++;
        }
        if (_at == digits || (_text[digits] == '0' && _at - digits > 1)) {
            return fail("a number that does not read");
        }
        if (_at < _text.size() && _text[_at] == '.') {
            whole = false;
            const size_t fraction = ++_at;
            while (_at < _text.size() && _text[_at] >= '0' && _text[_at] <= '9') {
                _at++;
            }
            if (_at == fraction) {
                return fail("a fraction without its digits");
            }
        }
        if (_at < _text.size() && (_text[_at] == 'e' || _text[_at] == 'E')) {
            whole = false;
            _at++;
            if (_at < _text.size() && (_text[_at] == '+' || _text[_at] == '-')) {
                _at++;
            }
            const size_t exponent = _at;
            while (_at < _text.size() && _text[_at] >= '0' && _text[_at] <= '9') {
                _at++;
            }
            if (_at == exponent) {
                return fail("an exponent without its digits");
            }
        }
        const std::string token(_text.substr(start, _at - start));
        out._kind = Json::Kind::NUMBER;
        out._number = strtod(token.c_str(), nullptr);
        if (whole) {
            errno = 0;
            const long long value = strtoll(token.c_str(), nullptr, 10);
            out._is_whole = errno == 0;
            out._whole = out._is_whole ? static_cast<int64_t>(value) : 0;
        }

        return true;
    }

    std::string_view _text;
    size_t _at{0};
    std::string _error;
};

bool Json::parse(const std::string_view text, Json &out, std::string &error) {
    Json value;
    JsonReader reader(text);
    if (!reader.document(value, error)) {
        return false;
    }
    out = std::move(value);

    return true;
}

const Json *Json::find(const std::string_view key) const {
    if (_kind != Kind::OBJECT) {
        return nullptr;
    }
    for (size_t i = 0; i < _keys.size(); i++) {
        if (_keys[i] == key) {
            return &_items[i];
        }
    }

    return nullptr;
}

} // namespace nxs_ros2
