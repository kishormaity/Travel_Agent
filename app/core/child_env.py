"""Only the local runtime and Fli listener settings belong in the child."""
import os


def fli_environment(base_dir):
    names = {"SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "PATH", "PATHEXT",
             "LANG", "LC_ALL", "FLI_HOST", "FLI_PORT", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    return {**{k: v for k, v in os.environ.items() if k.upper() in names},
            "PYTHONPATH": base_dir, "PYTHON_DOTENV_DISABLED": "1", "PYTHONUTF8": "1"}
