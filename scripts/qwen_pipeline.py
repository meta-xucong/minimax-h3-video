# -*- coding: utf-8 -*-
"""Run a user-finalized design after the user switches DSH and GPU modes."""
import argparse
import csv
import json
import io
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
H3_RUN = os.path.join(HERE, 'h3_run.py')
COMFY_BASE = 'http://127.0.0.1:8188'
OLLAMA_BASE = 'http://127.0.0.1:11434'


def service_ready(url, endpoint, timeout=4):
    try:
        request = urllib.request.Request(url + endpoint)
        with urllib.request.urlopen(request, timeout=timeout):
            return True
    except Exception:
        return False


def ollama_processes():
    result = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'],
                            capture_output=True, timeout=15, check=True)
    output = result.stdout.decode('utf-8', errors='replace')
    names = {'ollama.exe', 'ollama app.exe', 'llama-server.exe'}
    return [row[0] for row in csv.reader(output.splitlines())
            if row and row[0].lower() in names]


def main():
    if hasattr(sys.stdout, 'buffer'):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8',
                                      errors='replace')
    parser = argparse.ArgumentParser(
        description='Run a finalized prompt after manual Qwen-to-ComfyUI switching.')
    parser.add_argument('--design-file', required=True,
                        help='JSON file containing the user-approved prompt')
    parser.add_argument('--timeout', type=int, default=None,
                        help='generation timeout in seconds (default: h3_run.py default)')
    args = parser.parse_args()

    design_path = os.path.abspath(args.design_file)
    try:
        with open(design_path, 'r', encoding='utf-8-sig') as design_file:
            design = json.load(design_file)
    except (OSError, json.JSONDecodeError) as exc:
        parser.error(f'cannot read finalized design file: {exc}')

    if not isinstance(design, dict) or not isinstance(design.get('prompt'), str) \
            or not design['prompt'].strip():
        parser.error('design file must contain a non-empty string field named prompt')
    prefix = design.get('prefix', 'H3_run')
    if not isinstance(prefix, str) or not prefix.strip():
        parser.error('prefix must be a non-empty string')

    command = [sys.executable, H3_RUN, '--require-ready', '--watch', '--prompt',
               design['prompt'], '--prefix', prefix]
    integer_fields = ('seed', 'steps', 'length', 'width', 'height')
    for name in integer_fields:
        value = design.get(name)
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, int):
                parser.error(f'{name} must be an integer')
            command.extend(['--' + name.replace('_', '-'), str(value)])
    strength = design.get('lora_strength')
    if strength is not None:
        if isinstance(strength, bool) or not isinstance(strength, (int, float)):
            parser.error('lora_strength must be numeric')
        command.extend(['--lora-strength', str(strength)])
    if isinstance(design.get('seed'), int) and design['seed'] < 0:
        parser.error('seed must be zero or greater')
    if isinstance(design.get('steps'), int) and design['steps'] <= 0:
        parser.error('steps must be positive')
    if isinstance(design.get('length'), int) and design['length'] <= 0:
        parser.error('length must be positive')
    if isinstance(design.get('width'), int) and design['width'] <= 0:
        parser.error('width must be positive')
    if isinstance(design.get('height'), int) and design['height'] <= 0:
        parser.error('height must be positive')
    if isinstance(design.get('lora_strength'), (int, float)) \
            and not 0 <= design['lora_strength'] <= 2:
        parser.error('lora_strength must be between 0 and 2')

    # ---- image fields ----
    # video frame count: length snapped up to the model's 17k+5 grid
    length_value = design.get('length', 124)
    frame_count = length_value
    while frame_count % 17 != 5:
        frame_count += 1

    def image_path(value, field):
        if not isinstance(value, str) or not value.strip():
            parser.error(f'{field} must be a non-empty string path')
        path = os.path.abspath(value)
        if not os.path.isfile(path):
            parser.error(f'{field}: file not found: {path}')
        return path

    first_frame = design.get('first_frame')
    if first_frame is not None:
        command.extend(['--first-frame', image_path(first_frame, 'first_frame')])
    last_frame = design.get('last_frame')
    if last_frame is not None:
        command.extend(['--last-frame', image_path(last_frame, 'last_frame')])

    keyframes = design.get('keyframes')
    if keyframes is not None:
        if not isinstance(keyframes, list) or not keyframes:
            parser.error('keyframes must be a non-empty array of {path, frame_idx}')
        for i, kf in enumerate(keyframes):
            if not isinstance(kf, dict) or 'path' not in kf or 'frame_idx' not in kf:
                parser.error(f'keyframes[{i}] must be an object with path and frame_idx')
            idx = kf['frame_idx']
            if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0:
                parser.error(f'keyframes[{i}].frame_idx must be a non-negative integer')
            if idx >= frame_count:
                parser.error(f'keyframes[{i}].frame_idx ({idx}) must be less than the '
                             f'video frame count ({frame_count} for length={length_value})')
            command.extend(['--keyframe',
                            f'{image_path(kf["path"], f"keyframes[{i}].path")}:{idx}'])

    refs = design.get('refs')
    if refs is not None:
        if not isinstance(refs, list) or not refs:
            parser.error('refs must be a non-empty array of image paths')
        if len(refs) > 9:
            parser.error('refs supports at most 9 images')
        for i, ref in enumerate(refs):
            command.extend(['--ref', image_path(ref, f'refs[{i}]')])

    if refs and (first_frame is not None or last_frame is not None
                 or keyframes is not None):
        parser.error('refs cannot be combined with first_frame/last_frame/keyframes')
    if args.timeout is not None:
        command.extend(['--timeout', str(args.timeout)])

    running = ollama_processes()
    ollama_ready = service_ready(OLLAMA_BASE, '/api/version')
    comfyui_ready = service_ready(COMFY_BASE, '/system_stats')
    if running or ollama_ready or not comfyui_ready:
        print('Execution stopped. Confirm Ollama/Qwen is stopped and ComfyUI is ready')
        print('in the 8199 console, select the AISelf model in DSH, then enter 继续.')
        sys.exit(10)

    print(f'Running approved design from {design_path}')
    result = subprocess.run(command)
    if result.returncode:
        sys.exit(result.returncode)


if __name__ == '__main__':
    main()
