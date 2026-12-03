"""The Preview bridge may use only the verified binary with the same guard inputs."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from build_config import BuildConfigError
from scripts import build_vision_train_core_bootloader as bootloader


class OriginalAdmissionTests(unittest.TestCase):
  def test_select_only_exact_compatible_binary(self):
    with TemporaryDirectory() as tmp:
      root = Path(tmp)
      original = root / 'source-admission-runw.exe'
      original.write_bytes(b'original reviewed fixture')
      fixed = hashlib.sha256(original.read_bytes()).hexdigest()
      fresh = root / 'runw.exe'
      fresh.write_bytes(b'fresh exe fixture')
      proof = root / 'source-admission-toolchain.json'
      receipt = dict.fromkeys(bootloader.ADMISSION_CONTRACT, 'reviewed input')
      receipt['bootloader_sha256'] = hashlib.sha256(fresh.read_bytes()).hexdigest()
      proof.write_text(json.dumps({**receipt, 'bootloader_sha256': fixed}), encoding='utf-8')
      with patch.object(bootloader, 'PREVIEW_1042_BOOTLOADER_SHA256', fixed):
        for changed in bootloader.ADMISSION_CONTRACT:
          with self.subTest(changed=changed), self.assertRaises(BuildConfigError):
            bootloader.selectOriginalAdmission(root, fresh, {**receipt, changed: 'changed'})
        self.assertEqual(fresh.read_bytes(), b'fresh exe fixture')
        bootloader.selectOriginalAdmission(root, fresh, receipt)
        self.assertEqual(fresh.read_bytes(), original.read_bytes())
        self.assertEqual(receipt['bootloader_sha256'], fixed)
        self.assertNotEqual(receipt['fresh_bootloader_sha256'], fixed)
        original.write_bytes(b'wrong binary')
        with self.assertRaises(BuildConfigError):
          bootloader.selectOriginalAdmission(root, fresh, receipt)
