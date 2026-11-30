from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[2] / "app/src/main/cpp/olr/file_cache.c"


class OlrFileCacheTest(unittest.TestCase):
    def test_only_bounded_regular_image_files_receive_advice(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            helper = root / "helper.c"
            helper.write_text(
                f'#include "{SOURCE}"\n'
                '#include <stdio.h>\n'
                'int main(int argc, char **argv) {\n'
                '    if (argc != 3) return 2;\n'
                '    printf("%lld\\n", (long long)advise_image_file(argv[1], argv[2], 65536));\n'
                '}\n'
            )
            program = root / "helper"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", str(helper), "-o", str(program)], check=True)

            original = bytes(range(256)) * 64
            image = root / ("a" * 64 + ".1")
            image.write_bytes(original)
            with image.open("rb") as handle:
                self.assertEqual(handle.read(), original)

            def advise(path):
                return int(subprocess.check_output([str(program), str(root), path.name], text=True))

            self.assertEqual(advise(image), len(original))
            self.assertEqual(image.read_bytes(), original)
            metadata = root / ("a" * 64 + ".0")
            metadata.write_bytes(original)
            self.assertEqual(advise(metadata), 0)
            symlink = root / ("b" * 64 + ".1")
            symlink.symlink_to(image)
            self.assertEqual(advise(symlink), 0)
            hardlink = root / ("c" * 64 + ".1")
            hardlink.hardlink_to(image)
            self.assertEqual(advise(hardlink), 0)
            self.assertEqual(advise(image), 0)
            oversized = root / ("d" * 64 + ".1")
            oversized.write_bytes(b"x" * 65537)
            self.assertEqual(advise(oversized), 0)
