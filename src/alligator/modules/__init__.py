"""The modules of the interface. Each one is a list of pages in the left menu.

To add a module: create a file here with a PAGES list like replenishment.py,
then add it to MODULES. Nothing else has to change.
"""
from . import replenishment

MODULES = {"Replenishment": replenishment.PAGES}
