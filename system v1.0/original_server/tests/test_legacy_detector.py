import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

from original_server.legacy_detector import LegacyDetector, trusted_md_checkpoint


class LegacyDetectorTests(unittest.TestCase):
    def test_override_is_scoped_to_md_and_restored_on_failure(self):
        original = Mock()
        torch = SimpleNamespace(load=original)
        with self.assertRaises(RuntimeError):
            with trusted_md_checkpoint(torch, 'md.pt'):
                torch.load('md.pt', map_location='cpu')
                original.assert_called_with('md.pt', map_location='cpu', weights_only=False)
                torch.load('species.pt')
                original.assert_called_with('species.pt')
                torch.load('md.pt', weights_only=True)
                original.assert_called_with('md.pt', weights_only=True)
                raise RuntimeError('load failure')
        self.assertIs(torch.load, original)

    def test_detector_loads_cpu_once_and_restores_torch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'md.pt'
            path.touch()
            detector = LegacyDetector()
            detector.path = path
            torch = SimpleNamespace(load=Mock())
            original = torch.load
            model = Mock()
            model.return_value.pandas.return_value.xyxyn = [Mock()]
            model.return_value.pandas.return_value.xyxyn[0].to_dict.return_value = []
            def load(filename, device):
                self.assertEqual(device, 'cpu')
                torch.load(filename)
                original.assert_called_with(filename, weights_only=False)
                return model
            yolo = SimpleNamespace(load=Mock(side_effect=load))
            with patch.dict('sys.modules', {'torch': torch, 'yolov5': yolo}):
                self.assertEqual(detector.detect('image.jpg', .1)['detections'], [])
                self.assertIs(torch.load, original)
                detector.detect('image.jpg', .25)
            self.assertEqual(yolo.load.call_count, 1)
            self.assertEqual(model.conf, .25)


if __name__ == '__main__':
    unittest.main()
