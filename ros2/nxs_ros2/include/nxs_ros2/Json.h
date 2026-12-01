// Copyright (c) 2026 Aliensense.
// SPDX-License-Identifier: Apache-2.0

#pragma once

#include <stdint.h>

#include <string>
#include <string_view>
#include <vector>

namespace nxs_ros2 {

/**
 * @brief   One value of a JSON document, read whole: the tool's documents
 *          the camera node reads (`nxs describe <port>/<link> --json`).
 *
 * @details A number keeps its whole value where its text has no fraction
 *          and no exponent and fits 64 bits (`is_whole`). An object keeps
 *          its members in the document's order, and `find` takes the first
 *          of a key. The reader takes JSON's grammar and refuses anything
 *          past it, a trailing comma among it. It needs no ROS 2, so the
 *          posix tests run it.
 */
class Json {
public:
    /// The kinds of value.
    enum class Kind : uint8_t {
        NUL,
        BOOL,
        NUMBER,
        STRING,
        ARRAY,
        OBJECT,
    };

    /**
     * @brief   Read a whole document.
     * @param   text   The document.
     * @param   out    Receives its value.
     * @param   error  Receives where and why the text does not read.
     * @return  true where the whole text is one JSON value.
     */
    static bool parse(std::string_view text, Json &out, std::string &error);

    /**
     * @brief   An object's member.
     * @param   key  The member's key.
     * @return  The first member of that key, nullptr for none or for a value that is no object.
     */
    [[nodiscard]] const Json *find(std::string_view key) const;

    [[nodiscard]] Kind kind() const {
        return _kind;
    }

    /// A bool's value, false for another kind.
    [[nodiscard]] bool boolean() const {
        return _boolean;
    }

    /// A number's value, 0 for another kind.
    [[nodiscard]] double number() const {
        return _number;
    }

    /// Whether a number was written whole and fits `int64_t` (`whole`).
    [[nodiscard]] bool is_whole() const {
        return _is_whole;
    }

    /// A whole number's value, 0 for another value.
    [[nodiscard]] int64_t whole() const {
        return _whole;
    }

    /// A string's text, empty for another kind.
    [[nodiscard]] const std::string &text() const {
        return _text;
    }

    /// An array's items, or an object's member values in their order; empty for another kind.
    [[nodiscard]] const std::vector<Json> &items() const {
        return _items;
    }

private:
    friend class JsonReader;

    Kind _kind{Kind::NUL};
    bool _boolean{false};
    bool _is_whole{false};
    double _number{0.0};
    int64_t _whole{0};
    std::string _text;
    std::vector<Json> _items;
    /// An object's keys, one per item.
    std::vector<std::string> _keys;
};

} // namespace nxs_ros2
