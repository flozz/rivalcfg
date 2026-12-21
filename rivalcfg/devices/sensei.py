from .. import usbhid, handlers

# Onboard profile blob (feature report id 0x05, 1025 bytes on the wire including
# the report id). The device expects the whole profile to be written at once
# with the following sequence on the command report (id 0x03) around it:
#
#   SET_REPORT feature rid=0x03 10 00 00 00 00 00 00   (init)
#   SET_REPORT feature rid=0x03 02 00 00 00 00 00 00   (init)
#   SET_REPORT feature rid=0x03 04 00 00 00 00 00 00   (init)
#   SET_REPORT feature rid=0x03 00 00 00 00 00 00 00   (init)
#   SET_REPORT feature rid=0x03 00 00 08 00 00 00 00   (prepare profile write)
#   SET_REPORT feature rid=0x05 <blob>
#   GET_REPORT feature rid=0x03 (drain: the device only accepts the commit
#                                 right after a read)
#   SET_REPORT feature rid=0x03 00 00 08 01 00 00 00   (commit)
#   SET_REPORT feature rid=0x05 <1025 zero bytes>     (clear buffer: the
#                                 profile is only stored to the internal
#                                 memory when the buffer is cleared)
#   GET_REPORT feature rid=0x03
#
# Layout of the 1024 bytes payload (offsets relative to the payload start,
# i.e. without the report id byte):
#
#   0x01..0x10  profile name (16 bytes)
#   0x17        wheel LED: r, g, b, mode
#   0x1B        logo LED: r, g, b, mode
#   0x1F        LCD contrast
#   0x20        LCD brightness
#   0x34..0x3D  CPI preset 1: x (u16le), y (u16le), LED r, g, b, mode, pad
#   0x3D..0x46  CPI preset 2: same layout
#   0xC8        LCD display flag (0x01 = show the bitmap)
#   0xC9..0x2C8 LCD bitmap (512 bytes, 128x32 pixels, 1 bit per pixel)
#
# This is the "Default" profile as written by the official SteelSeries GG
# software.
_ONBOARD_PROFILE_TEMPLATE = bytes.fromhex(
    "0044656661756c74000000000000000000000800000101ffc800ffffc800ff0505000000000000000000000000000000"
    "0000000040064006000000ff00800c800cffc800ff001000000000000000000000000000000000000000000000000000"
    "00000000000001000000000000020000000000000400000000000008000000000000100000000000024e000000000002"
    "4b0000000000090000000000000101000000000001ff0000000000000000000000000000000000000000000000000000"
    "000000000000000001000000000000000000008000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000808080000000000000000000000000000000000000000000000000"
    "000000000000000000000080c0c080000000000000000000000000000000000000000000000000000000000c1edeecf0"
    "78b89fdf9fb878f0e0c00000c0e0f0381818387060401818ffffff1818c0e0f03818181838f0e0c000c0e0f038181818"
    "38f0e0c000ffffff00e0f0f8f83838387878706000c0e0f0f87838383878f0e0c000f8f8f8f8f078383800f9fbfbf900"
    "c0e0f0f87838383878f0e0c000e0f0f8f83838387878706000020707071f3f78f2efcdd8cdeff2783f1f07003071f3e3"
    "c7c6c6ee7c3800007fffffc0c01f3f7fe3c3c3c3c3e37331001f3f7fe3c3c3c3c3e3733100ffffff003173f7f7e7e7e7"
    "fe7e7e3c001f3f7f7ff7e7e7e7f7f7773300ffffffff0000000000ffffffff001f3f7f7ff7e7e7e7f7f77733003173f7"
    "f7e7e7e7fe7e7e3c00000000000000000000010101000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "00000000000000000000000000000000"
)

# Offsets (in the payload, without the report id) and formats of the fields
# of the onboard profile blob that can be set through rivalcfg.
_ONBOARD_FIELDS = {
    "wheel_led_color": {"offset": 0x17, "format": "rgb"},
    "logo_led_color": {"offset": 0x1B, "format": "rgb"},
    "cpi1_led_color": {"offset": 0x38, "format": "rgb"},
    "cpi2_led_color": {"offset": 0x41, "format": "rgb"},
    "cpi1": {"offset": 0x34, "format": "dpi"},
    "cpi2": {"offset": 0x3D, "format": "dpi"},
    "lift_detection": {"offset": 0x46, "format": "u16le"},
    "lcd_contrast": {"offset": 0x1F, "format": "byte"},
    "lcd_brightness": {"offset": 0x20, "format": "byte"},
    "lcd_display": {"offset": 0xC8, "format": "byte"},
    "lcd_image": {"offset": 0xC9, "format": "bytes"},
}

_RID3 = usbhid.HID_REPORT_TYPE_FEATURE


def _rid3_cmd(payload7):
    """Build a command report (id 0x03) entry."""
    return {
        "report_type": _RID3,
        "report_id": 0x03,
        "command": list(payload7),
    }


_RID3_DRAIN = {"get_feature_report": [0x03, 8]}


def _rid3_cmd_seq(payload7):
    """A command report (id 0x03) write followed by a read of the same report:
    the device processes one command at a time and expects the host to read
    the report status between two commands."""
    return [_rid3_cmd(payload7), _RID3_DRAIN]


# Commands sent before the profile blob is written (device init + prepare).
_ONBOARD_PRE_COMMANDS = [
    cmd
    for payload in [
        [0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        [0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        [0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        [0x00, 0x00, 0x08, 0x00, 0x00, 0x00, 0x00],
    ]
    for cmd in _rid3_cmd_seq(payload)
]

# Commands sent after the profile blob has been written: read the command
# report (the device only accepts the commit right after a read), commit the
# profile to the internal memory of the mouse, then clear the profile buffer
# (the profile is only stored when the buffer is cleared).
_ONBOARD_FOLLOWUP_COMMANDS = [
    _RID3_DRAIN,
    *_rid3_cmd_seq([0x00, 0x00, 0x08, 0x01, 0x00, 0x00, 0x00]),
    {
        "report_type": _RID3,
        "report_id": 0x05,
        "command": [0x00] * 1024,
        "packet_length": 1024,
    },
    _RID3_DRAIN,
]


def _read_onboard_profile(mouse):
    """Read the current onboard profile from the mouse.

    Sends the "read profile" command on the command report (id 0x03,
    subcommand 0x01), which loads the profile into the profile report
    buffer (id 0x05), then reads that report.

    :param mouse: The :class:`rivalcfg.mouse.Mouse` instance.
    :returns: The 1024 bytes profile payload, or ``None`` if the profile
              could not be read (e.g. dry-run/fake device).
    :rtype: bytes | None
    """
    try:
        mouse._hid_write(
            report_type=usbhid.HID_REPORT_TYPE_FEATURE,
            report_id=0x03,
            data=[0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00],
        )
        mouse._hid_device.get_feature_report(0x03, 8)
        response = mouse._hid_device.get_feature_report(0x05, 1025)
        blob = bytes(response)
        if blob[0] == 0x05 and any(blob[1:]):
            return blob[1:]
    except Exception:
        pass
    return None


def _onboard_profile_process(mouse, setting_info, *args):
    """Build the onboard profile blob (feature report id 0x05 payload) with
    the given setting applied.

    The blob is read back from the mouse on first use (read-modify-write),
    so that setting an onboard profile field does not reset the other
    fields to their factory defaults. The blob is then kept per mouse
    instance so that setting several onboard profile fields in a row does
    not reset the previously set ones. If the profile cannot be read back
    (e.g. fake device in dry-run mode), the built-in default profile is
    used.
    """
    if "_onboard_profile_blob" not in mouse.__dict__:
        read_back = _read_onboard_profile(mouse)
        mouse.__dict__["_onboard_profile_blob"] = bytearray(
            read_back if read_back is not None else _ONBOARD_PROFILE_TEMPLATE
        )
    blob = mouse.__dict__["_onboard_profile_blob"]
    field = _ONBOARD_FIELDS[setting_info["_onboard_field"]]
    offset = field["offset"]
    fmt = field["format"]
    if fmt == "rgb":
        red, green, blue = handlers.rgbcolor.process_value(setting_info, args[0])
        blob[offset : offset + 4] = bytes([red, green, blue, 0xFF])
    elif fmt == "byte":
        value = args[0]
        if not isinstance(value, int):
            value = setting_info["choices"][value]
        blob[offset] = value
    elif fmt == "u16le":
        value = int(args[0])
        blob[offset : offset + 2] = value.to_bytes(2, "little")
    elif fmt == "dpi":
        # CPI preset: x and y are both set to the given raw DPI value (u16le)
        value = int(args[0])
        blob[offset : offset + 2] = value.to_bytes(2, "little")
        blob[offset + 2 : offset + 4] = value.to_bytes(2, "little")
    elif fmt == "bytes":
        if args[0] is None:
            # Reset to a blank image
            blob[offset : offset + setting_info["length"]] = bytes(
                setting_info["length"]
            )
        else:
            data = handlers.file_bytes.process_value(setting_info, args[0])
            blob[offset : offset + len(data)] = bytes(data)
    else:
        raise ValueError("Unknown onboard profile field format: %s" % fmt)
    return list(blob)


def _onboard_setting(name, label, description, cli, value_type, default, **extra):
    """Generate an onboard profile setting dict."""
    setting = {
        "label": label,
        "description": description,
        "cli": cli,
        "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
        "report_id": 0x05,
        "command": [],
        "packet_length": 1024,
        "value_type": value_type,
        "value_processor": _onboard_profile_process,
        "_onboard_field": name,
        "pre_commands": _ONBOARD_PRE_COMMANDS,
        "followup_commands": _ONBOARD_FOLLOWUP_COMMANDS,
        "default": default,
    }
    setting.update(extra)
    return setting


profile = {
    "name": "SteelSeries Sensei",
    "models": [
        {
            "name": "SteelSeries Sensei",
            "vendor_id": 0x1038,
            "product_id": 0x1361,
            "endpoint": 1,
        },
    ],
    "settings": {
        "sensitivity1": {
            "label": "Sensitivity preset 1",
            "description": "Set sensitivity preset 1 (DPI)",
            "cli": ["-s", "--sensitivity1"],
            "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
            "command": [0x03, 0x01],
            "value_type": "range",
            "input_range": [90, 5670, 90],
            "output_range": [0x01, 0x3F, 1],
            "default": 1600,
        },
        "sensitivity2": {
            "label": "Sensitivity preset 2",
            "description": "Set sensitivity preset 2 (DPI)",
            "cli": ["-S", "--sensitivity2"],
            "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
            "command": [0x03, 0x02],
            "value_type": "range",
            "input_range": [90, 5670, 90],
            "output_range": [0x01, 0x3F, 1],
            "default": 3200,
        },
        "polling_rate": {
            "label": "Polling rate",
            "description": "Set polling rate (Hz)",
            "cli": ["-p", "--polling-rate"],
            "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
            "command": [0x04, 0x00],
            "value_type": "choice",
            "choices": {
                125: 0x04,
                250: 0x03,
                500: 0x02,
                1000: 0x01,
            },
            "default": 1000,
        },
        "led_brightness": {
            "label": "LED Brightness",
            "description": "Set the brightness of the LEDs",
            "cli": ["-l", "--led-brightness"],
            "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
            "command": [0x05, 0x01],
            "value_type": "choice",
            "choices": {
                "off": 0x01,
                "low": 0x02,
                "medium": 0x03,
                "high": 0x04,
            },
            "default": "high",
        },
        "light_effect": {
            "label": "Light effect",
            "description": "Set the light effect",
            "cli": ["-e", "--light-effect"],
            "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
            "command": [0x07, 0x01],
            "value_type": "choice",
            "choices": {
                "steady": 0x01,
                "breath": 0x03,
                1: 0x01,
                2: 0x02,
                3: 0x03,
                4: 0x04,
                "trigger": 0x05,
            },
            "default": "steady",
        },
        "buttons_mapping": {
            "label": "Buttons mapping",
            "description": "Set the mapping of the buttons",
            "cli": ["-b", "--buttons"],
            "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
            "command": [0x31, 0x00],
            "value_type": "buttons",
            "buttons": {
                "Button1": {"id": 0x01, "offset": 0x00, "default": "button1"},
                "Button2": {"id": 0x02, "offset": 0x03, "default": "button2"},
                "Button3": {"id": 0x03, "offset": 0x06, "default": "button3"},
                "Button4": {"id": 0x04, "offset": 0x09, "default": "button4"},
                "Button5": {"id": 0x05, "offset": 0x0C, "default": "button5"},
                "Button6": {"id": 0x06, "offset": 0x12, "default": "PageDown"},
                "Button7": {"id": 0x07, "offset": 0x0F, "default": "PageUp"},
                "Button8": {"id": 0x08, "offset": 0x15, "default": "dpi"},
            },
            # fmt: off
            "button_disable":     0x00,
            "button_keyboard":    0x10,
            "button_multimedia":  0x11,
            "button_dpi_switch":  0x30,
            "button_scroll_up":   None,
            "button_scroll_down": None,
            # fmt: on
            "button_field_length": 3,
            "default": "buttons(button1=button1; button2=button2; button3=button3; button4=button4; button5=button5; button6=PageDown; button7=PageUp; button8=dpi; layout=qwerty)",
        },
        #
        # Onboard profile settings (LCD display and per-DPI-preset LED
        # backlight). Each of them rewrites the whole onboard profile blob
        # (feature report id 0x05) and commits it to the mouse internal
        # memory.
        #
        "wheel_led_color": _onboard_setting(
            "wheel_led_color",
            "Wheel LED color",
            "Set the color of the wheel LED",
            ["--wheel-color"],
            "rgbcolor",
            "#FFC800",
        ),
        "logo_led_color": _onboard_setting(
            "logo_led_color",
            "Logo LED color",
            "Set the color of the logo LED",
            ["--logo-color"],
            "rgbcolor",
            "#FFC800",
        ),
        "cpi1_led_color": _onboard_setting(
            "cpi1_led_color",
            "CPI preset 1 LED color",
            "Set the backlight color shown when CPI preset 1 is active",
            ["--cpi1-led-color"],
            "rgbcolor",
            "#000000",
        ),
        "cpi2_led_color": _onboard_setting(
            "cpi2_led_color",
            "CPI preset 2 LED color",
            "Set the backlight color shown when CPI preset 2 is active",
            ["--cpi2-led-color"],
            "rgbcolor",
            "#FFC800",
        ),
        "cpi1": _onboard_setting(
            "cpi1",
            "CPI preset 1 (onboard profile)",
            "Set DPI of CPI preset 1 in the onboard profile (raw value)",
            ["--cpi1"],
            "range",
            1600,
            input_range=[90, 5670, 1],
            output_range=[90, 5670, 1],
        ),
        "cpi2": _onboard_setting(
            "cpi2",
            "CPI preset 2 (onboard profile)",
            "Set DPI of CPI preset 2 in the onboard profile (raw value)",
            ["--cpi2"],
            "range",
            3200,
            input_range=[90, 5670, 1],
            output_range=[90, 5670, 1],
        ),
        "lift_detection": _onboard_setting(
            "lift_detection",
            "Lift detection threshold (onboard profile)",
            "Set the lift detection threshold in the onboard profile (lower = less lift-off distance)",
            ["--lift"],
            "range",
            16,
            input_range=[1, 16, 1],
            output_range=[1, 16, 1],
        ),
        "lcd_contrast": _onboard_setting(
            "lcd_contrast",
            "LCD contrast",
            "Set the contrast of the LCD display",
            ["--lcd-contrast"],
            "choice",
            5,
            choices={1: 0x01, 2: 0x02, 3: 0x03, 4: 0x04, 5: 0x05},
        ),
        "lcd_brightness": _onboard_setting(
            "lcd_brightness",
            "LCD brightness",
            "Set the brightness of the LCD display",
            ["--lcd-brightness-level"],
            "choice",
            5,
            choices={1: 0x01, 2: 0x02, 3: 0x03, 4: 0x04, 5: 0x05},
        ),
        "lcd_display": _onboard_setting(
            "lcd_display",
            "LCD display",
            "Enable or disable the LCD display",
            ["--lcd-display"],
            "choice",
            "on",
            choices={"on": 0x01, "off": 0x00},
        ),
        "lcd_image": _onboard_setting(
            "lcd_image",
            "LCD image",
            "Set the image shown on the LCD display (raw 128x32 1bpp bitmap, 512 bytes)",
            ["--lcd-image"],
            "file_bytes",
            None,
            length=512,
        ),
    },
    "save_command": {
        "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
        "command": [0x09, 0x00],
    },
    "firmware_version": {
        "report_type": usbhid.HID_REPORT_TYPE_FEATURE,
        "command": [0x10, 0x00],
        "response_length": 2,
    },
}
