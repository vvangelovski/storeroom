import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .lab import setup

if __name__ == "__main__":
    with TemporaryDirectory() as root:
        setup(Path(root))
        import pytest
        from django.core.management import call_command

        call_command("migrate", verbosity=0)
        sys.exit(
            pytest.main(
                [
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "--tb=short",
                    str(Path(__file__).with_name("probes.py")),
                    *sys.argv[1:],
                ]
            )
        )
