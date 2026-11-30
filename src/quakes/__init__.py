"""USGS earthquake feed to a Bronze/Silver/Gold PostGIS warehouse.

Every module except :mod:`quakes.db` is pure Python with no I/O beyond what
its caller passes in, so the transforms and checks are unit-tested without a
database or Airflow.
"""

__version__ = "0.1.0"
