"""
The "file_bytes" type handles raw binary values read from a file.

This is useful for devices that expect a fixed-size binary blob (e.g. a
monochrome bitmap for a LCD screen).

Device Profile
--------------

Example of a file_bytes value type in a device profile:

::

    profile = {

        # ...

        "settings": {

            "lcd_image": {
                "label": "LCD image",
                "description": "Set the LCD image (raw 128x32 1bpp bitmap, 512 bytes)",
                "cli": ["--lcd-image"],
                "command": [0x02, 0x00],
                "value_type": "file_bytes",
                "length": 512,
                "default": None,
            },

        },

        # ...

    }


Functions
---------
"""

import os


def process_value(setting_info, path):
    """Called by the :class:`rivalcfg.mouse.Mouse` class when processing a
    "file_bytes" type setting.

    :param dict setting_info: The information dict of the setting from the
                              device profile.
    :param str path: The path of the file to read.
    :rtype: [int]
    """
    length = setting_info.get("length", 0)
    if not os.path.isfile(path):
        raise ValueError("Not a valid file: %s" % path)
    with open(path, "rb") as file_:
        data = file_.read()
    if length and len(data) != length:
        raise ValueError(
            "Invalid file size for %s: expected %i bytes, got %i"
            % (path, length, len(data))
        )
    return list(data)


def add_cli_option(cli_parser, setting_name, setting_info):
    """Add the given "file_bytes" type setting to the given CLI arguments parser.

    :param ArgumentParser cli_parser: An :class:`ArgumentParser` instance.
    :param str setting_name: The name of the setting.
    :param dict setting_info: The information dict of the setting from the
                              device profile.
    """
    description = "%s (path of a %i bytes binary file)" % (
        setting_info["description"],
        setting_info.get("length", 0),
    )
    cli_parser.add_argument(
        *setting_info["cli"],
        dest=setting_name,
        help=description,
        type=str,
        metavar=setting_name.upper(),
    )
