import pytest

from rivalcfg.handlers import file_bytes


class TestProcessValue(object):
    @pytest.fixture
    def setting_info(self):
        return {
            "value_type": "file_bytes",
            "length": 4,
        }

    def test_read_file(self, setting_info, tmp_path):
        f = tmp_path / "blob.bin"
        f.write_bytes(bytes([0x01, 0x02, 0x03, 0x04]))
        assert file_bytes.process_value(setting_info, str(f)) == [1, 2, 3, 4]

    def test_invalid_path(self, setting_info, tmp_path):
        with pytest.raises(ValueError):
            file_bytes.process_value(setting_info, str(tmp_path / "nope.bin"))

    def test_invalid_length(self, setting_info, tmp_path):
        f = tmp_path / "blob.bin"
        f.write_bytes(bytes([0x01, 0x02]))
        with pytest.raises(ValueError):
            file_bytes.process_value(setting_info, str(f))

    def test_no_length_check(self, tmp_path):
        setting_info = {"value_type": "file_bytes"}
        f = tmp_path / "blob.bin"
        f.write_bytes(bytes([0x01, 0x02]))
        assert file_bytes.process_value(setting_info, str(f)) == [1, 2]
