"""Load the local research checkpoint for isolated-letter comparisons."""
import hashlib
import io
import json
from pathlib import Path
from string import ascii_uppercase

from .popsign_model import decode_rgb, make_model, tensorize


class AlphabetPreview:
    def __init__(self, root):
        import torch

        root = Path(root)
        report = json.loads((root / 'report.json').read_text(encoding='utf-8'))
        weights = (root / 'model.pt').read_bytes()
        if (report['model_family'] != 'proprietary_asl_alphabet_v1'
                or report['representation'] != 'whole_clip_rgb'
                or report['letters'] != list(ascii_uppercase)
                or report['status'] != 'experimental'
                or report['production_promotion'] is not False
                or report['checkpoint_roundtrip_passed'] is not True
                or hashlib.sha256(weights).hexdigest() != report['checkpoint_sha256']):
            raise ValueError('Invalid alphabet preview checkpoint')
        self.model = make_model(label_count=len(ascii_uppercase))
        self.model.load_state_dict(torch.load(io.BytesIO(weights), map_location='cpu', weights_only=True))
        self.model.eval()
        metrics = report['evaluation_metrics']
        self.evaluation = {'correct': metrics['correct'], 'examples': metrics['examples'],
                           'split': report['split'], 'excluded_letters': report.get('letters_without_evaluation', [])}

    def predict(self, video, mime, *, allow_audio=True, max_duration_s=30):
        import torch

        frames, _ = decode_rgb(video, mime, allow_audio=allow_audio, max_duration_s=max_duration_s)
        with torch.inference_mode():
            logits = self.model(tensorize(frames[None, ...]))
        if not torch.isfinite(logits).all():
            raise ValueError('Invalid alphabet prediction')
        return ascii_uppercase[int(logits.argmax(dim=1).item())]
