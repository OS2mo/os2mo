# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0

# Writes are governed by the "os2mo-admin" role, reads by the "os2mo-reader" role.
# "os2mo-owner" grants write access to owned entities via the owner write rules.
ALL_PERMISSIONS = {"os2mo-admin", "os2mo-reader", "os2mo-owner"}
