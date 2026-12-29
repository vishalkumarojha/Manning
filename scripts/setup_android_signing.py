"""Configure Manning's persistent Android release key on its owner's computer."""
import base64
import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys

REPO = "vishalkumarojha/Manning"
ALIAS = "manning"
NAMES = ("ANDROID_KEYSTORE_B64", "ANDROID_KEYSTORE_PASSWORD",
         "ANDROID_KEY_ALIAS", "ANDROID_KEY_PASSWORD")


def gh(*args, **kwargs):
    return subprocess.run(["gh", *args, "--repo", REPO], check=True, **kwargs)


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Run this script in an interactive terminal.")
    for program in ("gh", "keytool"):
        if not shutil.which(program):
            raise SystemExit(f"Install {program} and add it to PATH first.")
    result = gh("secret", "list", capture_output=True, text=True)
    existing = {line.split()[0] for line in result.stdout.splitlines() if line.strip()}
    configured = existing.intersection(NAMES)
    if configured == set(NAMES):
        print("Signing secrets are already configured. No keys or secrets changed.")
    else:
        key = Path.home() / ".manning" / "signing" / "manning-release.jks"
        if configured and not key.is_file():
            raise SystemExit("Some secrets exist but the original local key is missing. Restore it; do not generate a replacement.")
        if key.exists() and not key.is_file():
            raise SystemExit("The keystore path is not a file.")
        if key.is_file():
            print(f"Reusing existing key: {key}")
            if configured and input("Confirm these existing GitHub secrets belong to this exact key [yes/no]: ") != "yes":
                raise SystemExit("No changes made.")
        password = getpass.getpass("Keystore and key password (16+ ASCII letters/digits): ")
        if len(password) < 16 or not password.isascii() or not password.isalnum():
            raise SystemExit("Use at least 16 ASCII letters/digits.")
        if not key.exists() and password != getpass.getpass("Confirm password: "):
            raise SystemExit("Passwords do not match.")
        env = dict(os.environ, MANNING_KEYTOOL_PASSWORD=password)
        key.parent.mkdir(parents=True, exist_ok=True)
        if not key.exists():
            subprocess.run(["keytool","-genkeypair","-storetype","JKS",
                "-keystore",str(key),"-alias",ALIAS,"-keyalg","RSA","-keysize","3072",
                "-validity","10000","-dname","CN=Manning Android Release",
                "-storepass:env","MANNING_KEYTOOL_PASSWORD",
                "-keypass:env","MANNING_KEYTOOL_PASSWORD"], env=env, check=True)
        subprocess.run(["keytool","-list","-keystore",str(key),"-alias",ALIAS,
            "-storepass:env","MANNING_KEYTOOL_PASSWORD"],env=env,check=True,
            stdout=subprocess.DEVNULL)
        print(f"Keep your original key at {key} and back it up privately.")
        if input("Have you backed up the key and saved its password securely [yes/no]? ") != "yes":
            raise SystemExit("Key retained locally. No secrets uploaded.")
        vals = (base64.b64encode(key.read_bytes()), password.encode(),
                ALIAS.encode(), password.encode())
        for name, value in zip(NAMES, vals):
            if name not in configured:
                gh("secret","set",name,input=value)
                print(f"Configured {name}")
        print("GitHub signing secrets configured; no private key committed to Git.")
    if input("Start the tested Android release workflow now [yes/no]? ") == "yes":
        gh("workflow","run","ci-release.yml","--ref","main","-f","publish_android=true")
        print("Workflow requested. Check GitHub Actions for its result.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        raise SystemExit("A required command failed. No existing signing secrets were overwritten. Review the error above.")
