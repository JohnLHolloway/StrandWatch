import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw
from strandwatch import Guard, classify, trigger


class Tests(unittest.TestCase):
    def test_detection(self):
        ref = Image.new('RGB', (60, 40), 'gray')
        for color in ['black', 'white', 'blue']:
            frame = ref.copy()
            ImageDraw.Draw(frame).line((8, 0, 40, 39), fill=color, width=4)
            self.assertEqual(classify(ref, frame, 4), 'present')
        self.assertEqual(classify(ref, ref, 4), 'empty')
        self.assertEqual(classify(ref, Image.new('RGB', ref.size), 4), 'unknown')
        ImageDraw.Draw(frame).rectangle((0, 0, 59, 19), fill='gray')
        self.assertEqual(classify(ref, frame, 4), 'unknown')

    def test_debounce(self):
        guard = Guard()
        states = ['empty']*9 + ['present']*3 + ['empty']*4 + ['duplicate'] + ['empty']*8
        self.assertEqual([i for i, s in enumerate(states) if guard.update('a', s)], [21])

    def test_job_change(self):
        guard = Guard()
        for state in ['present']*3 + ['empty']*4:
            guard.update('a', state)
        self.assertFalse(guard.update('b', 'empty'))
        self.assertFalse(guard.armed)

    @patch('strandwatch.request')
    def test_pause(self, request):
        request.side_effect = [b'{"result":{"status":{"print_stats":{"state":"printing","filename":"a"},"pause_resume":{"is_paused":false}}}}', b'{"result":"ok"}']
        trigger('http://localhost', 'a')
        request.assert_called_with('http://localhost/printer/print/pause', post=True)

    @patch('strandwatch.request')
    def test_paused(self, request):
        request.return_value = b'{"result":{"status":{"print_stats":{"state":"paused"}}}}'
        trigger('http://localhost', 'a')
        self.assertEqual(request.call_count, 1)
