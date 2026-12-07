"""Commands of the ``magnetdb`` CLI, one module per command or group of commands.

Each module holds the handlers (``cmd_*``), ``add_parsers`` (the options) and
``COMMANDS`` (which handler runs for which action). To add a command, edit its
module only, then the usage text in ``magnetdb.py``; a new module also goes in
the list of ``magnetdb.py``. ``args`` and ``loading`` hold shared code.
"""
