#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Destination driver registry.

Adding a destination: subclass BaseDestination in a new module here and add
the class to DRIVERS. The engine only uses the BaseDestination interface.
"""

from .base import BaseDestination, DestinationError
from .glpi import GLPIDestination

DRIVERS = {
    "glpi": GLPIDestination,
}


def available_drivers():
    return sorted(DRIVERS)


def get_destination(driver, config):
    name = (driver or "").strip().lower()
    cls = DRIVERS.get(name)
    if cls is None:
        raise DestinationError(
            f"Unknown destination driver {driver!r}. Available: {', '.join(sorted(DRIVERS))}"
        )
    return cls(config)
