#!/usr/bin/env python
"""Donne à Ansible le mot de passe du coffre, lu hors du dépôt."""

import os
import pathlib

password = os.environ.get("PHOENIX_VAULT_PASSWORD")
print(password or (pathlib.Path.home() / ".phoenix-dr" / "vault-pass").read_text(encoding="utf-8").strip())
