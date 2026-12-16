"""Prepare and audit a local, signer-disjoint ASL collection."""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
from string import ascii_uppercase
from tempfile import NamedTemporaryFile
from datetime import date

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG = ROOT / 'ml/data/proprietary-asl-collection-v1.json'
SPLITS = ('train', 'development', 'test', 'playback')
RECOGNITION_TYPES = ('letter', 'word', 'utterance', 'negative')
CODE = re.compile(r'[A-Za-z0-9_-]{1,64}')
REVIEW_COLUMNS = ('slot_id', 'signer_code', 'kind', 'prompt', 'pilot', 'decision', 'file', 'sha256',
                  'session_code', 'device', 'permission_reference', 'use_authorized',
                  'reviewer_code', 'actual_meaning', 'audio_authorized', 'playback_selected', 'notes')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def read_jsonl(path):
    with path.open(encoding='utf-8') as source:
        return [json.loads(line) for line in source if line.strip()]


def write_jsonl(path, records):
    with path.open('w', encoding='utf-8') as output:
        for record in records:
            output.write(json.dumps(record, ensure_ascii=False) + '\n')


def sha256(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def load_catalog(path):
    catalog = read_json(path)
    if (catalog['schema'] != 'neosignis.proprietary-asl-collection.v1'
            or catalog['language'] != 'ase' or catalog['letters'] != ascii_uppercase):
        raise ValueError('Expected the ASL v1 catalog with A through Z')
    for key, prefix, count in [('words', 'W', 12), ('utterances', 'P', 12), ('negatives', 'N', 3)]:
        if [p['id'] for p in catalog[key]] != [f'{prefix}{i:02}' for i in range(1, count + 1)]:
            raise ValueError(f'Invalid or incomplete {key} prompt identifiers')
        for prompt in catalog[key]:
            required_text(prompt, 'prompt')
            required_text(prompt, 'meaning')
    return catalog


def prompt_groups(catalog):
    letters = [
        {'id': f'L-{letter}', 'prompt': letter,
         'meaning': 'Include the full movement.' if letter in 'JZ' else 'Show the standalone letter clearly.'}
        for letter in catalog['letters']
    ]
    return {'letter': letters, 'word': catalog['words'], 'utterance': catalog['utterances'],
            'negative': catalog['negatives']}


def make_slot(signer, split, kind, prompt_id, take, pilot=False):
    return {'slot_id': f'{signer}_{prompt_id}_T{take:02}', 'signer_code': signer, 'split': split,
            'kind': kind, 'prompt_id': prompt_id, 'take': take, 'pilot': pilot}


def assignments(catalog):
    groups = prompt_groups(catalog)
    rows = {split: [] for split in SPLITS}
    pilot = catalog['pilot']
    signer_number = 0
    for split in SPLITS[:-1]:
        quota = catalog['splits'][split]
        for signer_index in range(quota['signers']):
            signer_number += 1
            signer = f'S{signer_number:02}'
            in_pilot = split == 'train' and signer_index < pilot['signers']
            for kind in RECOGNITION_TYPES[:-1]:
                for prompt in groups[kind]:
                    for take in range(1, quota[kind] + 1):
                        rows[split].append(make_slot(signer, split, kind, prompt['id'], take,
                                                     in_pilot and take <= pilot[kind]))
            for index in range(quota['negative']):
                prompt = groups['negative'][(index + signer_index) % len(groups['negative'])]
                rows[split].append(make_slot(signer, split, 'negative', prompt['id'], index + 1,
                                             in_pilot and index < pilot['negative']))
    for kind in RECOGNITION_TYPES[:-1]:
        for prompt in groups[kind]:
            for take in range(1, catalog['playback']['takes_per_prompt'] + 1):
                rows['playback'].append(make_slot('PB01', 'playback', kind, prompt['id'], take))
    return rows


def summarize(rows):
    return {kind: sum(row['kind'] == kind for row in rows) for kind in RECOGNITION_TYPES}


def read_review(path):
    with path.open(newline='', encoding='utf-8-sig') as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != list(REVIEW_COLUMNS):
            raise ValueError('Keep the review tracker column names and order')
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError('Review tracker has a row with the wrong number of fields')
    return rows


def write_review(output, rows):
    writer = csv.DictWriter(output, fieldnames=REVIEW_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)


def initialize(output, catalog_path):
    catalog = load_catalog(catalog_path)
    rows = assignments(catalog)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    catalog_copy = output / 'catalog.json'
    write_json(catalog_copy, catalog)
    digest = sha256(catalog_copy)
    write_json(output / 'prompt-approval.json', {
        'catalog_sha256': digest, 'decision': 'pending', 'reviewer_code': None, 'review_date': None,
    })
    write_json(output / 'plan.json', {
        'version': catalog['version'], 'catalog_sha256': digest,
        'planned_recognition_clips': sum(len(rows[split]) for split in SPLITS[:-1]),
        'pilot_recognition_clips': sum(row['pilot'] for row in rows['train']),
        'playback_takes': len(rows['playback']),
        'target_playback_assets': sum(len(group) for kind, group in prompt_groups(catalog).items()
                                      if kind != 'negative') * catalog['playback']['target_per_prompt'],
        'splits': {
            split: {'clips': len(records), 'signers': len({r['signer_code'] for r in records}),
                    'by_kind': summarize(records)}
            for split, records in rows.items()
        },
    })
    prompts = {p['id']: p['prompt'] for group in prompt_groups(catalog).values() for p in group}
    for split, records in rows.items():
        group = output / split
        group.mkdir(mode=0o700)
        (group / 'originals').mkdir(mode=0o700)
        for signer in sorted({r['signer_code'] for r in records}):
            (group / 'originals' / signer).mkdir(mode=0o700)
        write_jsonl(group / 'assignments.jsonl', records)
        with (group / 'review.csv').open('x', newline='', encoding='utf-8-sig') as review:
            write_review(review, [
                {key: row[key] for key in ('slot_id', 'signer_code', 'kind')}
                | {'prompt': prompts[row['prompt_id']], 'pilot': 'yes' if row['pilot'] else '',
                   'decision': 'pending'}
                for row in records
            ])
    return output / 'plan.json'


def required_text(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Missing {key}')
    return value


def media_path(originals, slot, relative):
    pattern = (rf"{slot['signer_code']}/{slot['slot_id']}(?:_R[0-9]{{2}})?"
               r'\.(?:mp4|mov|webm)')
    if re.fullmatch(pattern, relative, flags=re.ASCII | re.IGNORECASE) is None:
        raise ValueError('Use the assigned signer folder and slot filename')
    path = originals / relative
    if originals.is_symlink() or path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError('Expected an original file in the assigned folder')
    return path


def describe_video(path, allow_audio):
    import av

    if not 0 < path.stat().st_size <= 64 * 1024**2:
        raise ValueError('Original is empty or exceeds the 64 MiB intake limit')
    format_name = 'matroska' if path.suffix.lower() == '.webm' else 'mov'
    options = {'enable_drefs': '0'} if format_name == 'mov' else {}
    with av.open(path, format=format_name, options=options) as video:
        if len(video.streams.video) != 1:
            raise ValueError('Expected exactly one video stream')
        audio = len(video.streams.audio)
        if audio and not allow_audio:
            raise ValueError('Audio track requires documented permission or an audio-free reshoot')
        video.streams.video[0].codec_context.thread_count = 1
        first = previous = dimensions = None
        for count, frame in enumerate(video.decode(video=0), 1):
            if count > 3600 or not 0 < frame.width * frame.height <= 3840 * 2160:
                raise ValueError('Video exceeds intake decode bounds')
            if frame.pts is None or frame.time_base is None:
                raise ValueError('Video is missing frame timestamps')
            size = (frame.width, frame.height)
            stamp = frame.pts * frame.time_base
            if first is None:
                first, dimensions = stamp, size
            if size != dimensions or (previous is not None and stamp <= previous) or stamp - first > 30:
                raise ValueError('Video has changing dimensions, invalid timing, or exceeds 30 seconds')
            previous = stamp
        if first is None or previous == first:
            raise ValueError('Video needs at least two complete frames')
    width, height = dimensions
    return {'frames': count, 'width': width, 'height': height,
            'duration_to_last_frame_ms': round(float((previous - first) * 1000)), 'audio_streams': audio}


def load_split(output, split):
    catalog_path = output / 'catalog.json'
    catalog = load_catalog(catalog_path)
    approved = read_json(output / 'prompt-approval.json')
    digest = sha256(catalog_path)
    if digest != approved['catalog_sha256'] or digest != read_json(output / 'plan.json')['catalog_sha256']:
        raise ValueError('Intake catalog differs from the generated plan')
    group = output / split
    expected = assignments(catalog)[split]
    if read_jsonl(group / 'assignments.jsonl') != expected:
        raise ValueError('Assigned split, signer, or prompt differs from the plan')
    slots = {row['slot_id']: row for row in expected}
    review_path = group / 'review.csv'
    review = read_review(review_path)
    if len(review) != len(slots) or {row['slot_id'] for row in review} != set(slots):
        raise ValueError(f'Missing, unknown, or duplicated slot in {split}')
    prompts = {p['id']: p['prompt'] for rows in prompt_groups(catalog).values() for p in rows}
    for row in review:
        slot = slots[row['slot_id']]
        if (row['signer_code'] != slot['signer_code'] or row['kind'] != slot['kind']
                or row['prompt'] != prompts[slot['prompt_id']]
                or row['pilot'] != ('yes' if slot['pilot'] else '')):
            raise ValueError(f'Fixed assignment columns changed for {slot["slot_id"]}')
    return review_path, review, slots, approved, digest


def register_media(output, split):
    group = output / split
    review_path = group / 'review.csv'
    before = sha256(review_path)
    _, review, slots, _, _ = load_split(output, split)
    originals = group / 'originals'
    by_slot = defaultdict(list)
    for entry in originals.glob('*/*'):
        if entry.suffix.lower() in ('.mp4', '.mov', '.webm'):
            slot_id = re.sub(r'_R[0-9]{2}$', '', entry.stem)
            if slot_id in slots and entry.parent.name == slots[slot_id]['signer_code']:
                by_slot[slot_id].append(entry.relative_to(originals).as_posix())
    updated, needs_selection = 0, []
    for row in review:
        slot_id = row['slot_id']
        candidates = by_slot[slot_id]
        chosen = row['file']
        if not chosen and len(candidates) > 1:
            needs_selection.append(slot_id)
        if not chosen and len(candidates) == 1:
            chosen = candidates[0]
        if not chosen:
            continue
        path = media_path(originals, slots[slot_id], chosen)
        digest = sha256(path)
        if row['sha256'] and row['sha256'] != digest:
            raise ValueError(f'File changed or was replaced for {slot_id}. Review the retake first.')
        if row['decision'] == 'accepted' and not row['sha256']:
            raise ValueError(f'Reset {slot_id} to pending before registering a new file')
        if not row['sha256']:
            row.update(file=chosen, sha256=digest)
            updated += 1
    if updated:
        with NamedTemporaryFile(mode='w', dir=group, delete=False, newline='', encoding='utf-8-sig') as temp:
            temp_path = Path(temp.name)
            try:
                write_review(temp, review)
                temp.close()
                if before != sha256(review_path):
                    raise ValueError('Release the tracker from editing and retry registration')
                temp_path.replace(review_path)
            finally:
                temp_path.unlink(missing_ok=True)
    return {'split': split, 'registered': updated, 'select_file_for': needs_selection}


def audit(output, split, *, pilot_only=False):
    review_path, review, slots, approved, digest = load_split(output, split)
    accepted, sources, playback = [], set(), {}
    for record in review:
        slot_id = record['slot_id']
        slot = slots[slot_id]
        if pilot_only and not slot['pilot']:
            continue
        decision = record['decision']
        selected = record['playback_selected'] == 'yes'
        if selected and (split != 'playback' or decision != 'accepted' or slot['prompt_id'] in playback):
            raise ValueError(f'Playback selection must be unique and refer to approved playback: {slot_id}')
        if decision in ('pending', 'retake', 'rejected'):
            continue
        if decision != 'accepted':
            raise ValueError(f'Unknown review decision: {decision}')
        if (approved['decision'] != 'approved'
                or CODE.fullmatch(required_text(approved, 'reviewer_code')) is None):
            raise ValueError('Reviewer must approve the catalog before accepting content')
        date.fromisoformat(required_text(approved, 'review_date'))
        if record['use_authorized'] != 'yes':
            raise ValueError(f'Approved use is missing for {slot_id}')
        for field in ('session_code', 'permission_reference', 'reviewer_code'):
            if CODE.fullmatch(required_text(record, field)) is None:
                raise ValueError(f'Invalid {field} on {slot_id}')
        for field in ('actual_meaning', 'device'):
            required_text(record, field)
        path = media_path(review_path.parent / 'originals', slot, required_text(record, 'file'))
        media_hash = sha256(path)
        if record.get('sha256') != media_hash or media_hash in sources:
            raise ValueError(f'Missing, changed, or duplicate checksum: {slot_id}')
        sources.add(media_hash)
        metadata = describe_video(path, record['audio_authorized'] == 'yes')
        provenance = {name: record[name] for name in ('file', 'session_code', 'device', 'permission_reference',
                                                     'reviewer_code', 'actual_meaning')}
        accepted.append(slot | provenance | {'sha256': media_hash, 'technical': metadata})
        if selected:
            playback[slot['prompt_id']] = {'slot_id': slot_id, 'file': record['file'], 'sha256': media_hash}
    planned = sum(slot['pilot'] for slot in slots.values()) if pilot_only else len(slots)
    return {'split': split, 'pilot_only': pilot_only, 'catalog_sha256': digest,
            'planned': planned, 'accepted': len(accepted), 'accepted_by_kind': summarize(accepted),
            'complete': len(accepted) == planned, 'checked_media': accepted,
            'playback_selection': playback}


def verify_overlap(report_paths):
    signers, sources, splits, catalog_id = set(), set(), set(), None
    for path in report_paths:
        report = read_json(path)
        if report['split'] in splits or report['split'] not in SPLITS:
            raise ValueError('Provide one audit report per distinct split')
        splits.add(report['split'])
        if not catalog_id:
            catalog_id = report['catalog_sha256']
        if report['catalog_sha256'] != catalog_id:
            raise ValueError('Reports use different prompt catalogs')
        group = report['checked_media']
        group_signers = {row['signer_code'] for row in group}
        group_sources = {row['sha256'] for row in group}
        if signers & group_signers or sources & group_sources:
            raise ValueError('Signer or exact media overlap between split reports')
        signers.update(group_signers)
        sources.update(group_sources)
    return {'splits_checked': sorted(splits), 'checked_recordings': len(sources),
            'signer_code_or_exact_media_overlap_detected': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    init = actions.add_parser('init')
    init.add_argument('output', type=Path)
    init.add_argument('--catalog', type=Path, default=DEFAULT_CATALOG)
    check = actions.add_parser('audit')
    check.add_argument('output', type=Path)
    check.add_argument('split', choices=SPLITS)
    check.add_argument('--pilot', action='store_true')
    register = actions.add_parser('register')
    register.add_argument('output', type=Path)
    register.add_argument('split', choices=SPLITS)
    overlap = actions.add_parser('check-overlap')
    overlap.add_argument('report', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'init':
            result = read_json(initialize(args.output, args.catalog))
        elif args.action == 'register':
            result = register_media(args.output, args.split)
        elif args.action == 'audit':
            if args.pilot and args.split != 'train':
                raise ValueError('The first pilot uses training signers only')
            result = audit(args.output, args.split, pilot_only=args.pilot)
        else:
            if len(args.report) < 2:
                raise ValueError('Use at least two split reports to check overlap')
            result = verify_overlap(args.report)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, ImportError, KeyError, TypeError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
