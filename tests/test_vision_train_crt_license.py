"""The shipped Microsoft notice must match its original declared identity."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from build_config import BuildConfigError
from vision_train_modular_crt import prepareLicense


class LicenseSourceTests(unittest.TestCase):
  def setUp(self):
    temp = tempfile.TemporaryDirectory()
    self.addCleanup(temp.cleanup)
    self.root = Path(temp.name)
    self.target = self.root / 'delivered' / 'official.docx'
    self.copy = self.root / 'pinned.docx'
    self.raw = b'not a license: deterministic unit fixture'
    self.copy.write_bytes(self.raw)
    self.pin = {'bytes':len(self.raw), 'sha256':hashlib.sha256(self.raw).hexdigest()}

  def test_public_source_has_priority_without_reading_the_backup(self):
    self.copy.unlink()
    with patch('vision_train_modular_crt.downloadFile') as direct:
      self.assertEqual(prepareLicense(self.target, self.pin, self.copy), 'official_url')
      direct.assert_called_once_with(self.target, self.pin)

  def test_explicit_missing_or_forbidden_url_uses_only_exact_backup(self):
    for code in (403, 404, 410):
      with self.subTest(code=code), patch('vision_train_modular_crt.downloadFile',
          side_effect=HTTPError('https://example.invalid/notice', code, 'fixture', None, None)):
        target = self.target.with_name(str(code) + '.docx')
        self.assertEqual(prepareLicense(target, self.pin, self.copy), 'byte_identical_pinned_notice')
        self.assertEqual(target.read_bytes(), self.raw)
    self.copy.write_bytes(b'x' * len(self.raw))
    with patch('vision_train_modular_crt.downloadFile', side_effect=HTTPError('x',403,'no',None,None)):
      with self.assertRaises(BuildConfigError):
        prepareLicense(self.target, self.pin, self.copy)
    self.assertFalse(self.target.exists())

  def test_other_failures_and_no_backup_do_not_fall_back(self):
    for error, backup in ((BuildConfigError('official bytes changed'), self.copy),
                          (HTTPError('x',500,'server',None,None), self.copy),
                          (HTTPError('x',403,'refused',None,None), None)):
      with self.subTest(error=type(error).__name__,backup=bool(backup)), patch(
          'vision_train_modular_crt.downloadFile', side_effect=error):
        with self.assertRaises(type(error)):
          prepareLicense(self.target, self.pin, backup)
    self.assertFalse(self.target.exists())
