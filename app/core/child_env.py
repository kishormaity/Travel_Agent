"""Only the local runtime and Fli listener settings belong in the child."""
import os


def fli_environment(base_dir):
    names = {"SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "PATH", "PATHEXT",
             "LANG", "LC_ALL", "FLI_HOST", "FLI_PORT", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    if os.getenv("WAYFARER_FLIGHT_VERIFICATION"):
        names.add("WAYFARER_FLIGHT_VERIFICATION")
    return {**{k: v for k, v in os.environ.items() if k.upper() in names},
            "FLI_TIMEOUT":"8", "FLI_HOST":"127.0.0.1", "PYTHONPATH": base_dir, "PYTHON_DOTENV_DISABLED": "1", "PYTHONUTF8": "1"}
