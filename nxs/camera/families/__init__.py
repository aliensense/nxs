# Copyright (c) 2026 Aliensense.
# SPDX-License-Identifier: Apache-2.0

"""The law families the camera family carries, `generic` and `native`, one
directory each with its module and no facts file. The package discovery
loads them by path ahead of every other root (`nxs.discovery`). Nothing
imports them by this package's name. Each directory is a package so the
camera family's wheel carries it."""
