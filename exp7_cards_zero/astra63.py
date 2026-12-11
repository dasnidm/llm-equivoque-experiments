"""One-model extension of the frozen Exp7 card protocol."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
import time

from exp7_persistent.transport import SUPPORTED_CLI_VERSION
from .main_backup import sha
from .main_controller import ASSIGNMENTS, ASSIGNMENTS_SHA, controller
from .main_schedule import load
from .main_status import Dashboard, render
from .schedule import EFFORTS, encoded, rng_for

MODEL = 'gpt-6.3-astra'
RUN_ID = 'equivoque-exp7-cards-0to100-astra63-100x2-20261211'
BOARD = 'exp7/cards-0to100-gpt62-100x2-20261129'
RAW_BRANCH = 'raw/' + RUN_ID
CONTROL = 'control-astra63.json'
MARKER = '<!-- astra63-progress -->'
MANIFEST = Path(__file__).with_name('astra63_assignments.jsonl.gz')


def build():
    template = load(ASSIGNMENTS, ASSIGNMENTS_SHA)
    rows = []
    for wave in ('wave-1', 'wave-2'):
        group = []
        for trial in template:
            if trial['model'] != 'gpt-6-sol' or trial['stage'] != wave:
                continue
            effort, game, replicate = (trial[k] for k in ('effort', 'game', 'replicate'))
            config = f'{MODEL}-{effort}'
            group.append({**trial, 'run_id':RUN_ID, 'model':MODEL,
                          'trial_id':f'add63-{config}-{game}-{replicate:03d}',
                          'configuration_id':config, 'cell_id':f'{config}-{game}'})
        rng_for([RUN_ID, wave, 'execution-order']).shuffle(group)
        rows.extend(group)
    counts = Counter((x['effort'],x['game'],x['stage']) for x in rows)
    if len({x['trial_id'] for x in rows}) != 1200 or len(counts) != 12 or set(counts.values()) != {100}:
        raise ValueError('Astra 6.3 needs 100 definitions in each condition/effort/wave cell')
    return rows


def load_assignments(path, expected_sha):
    if sha(path) != expected_sha:
        raise ValueError('Assignment manifest hash mismatch')
    rows = [json.loads(line) for line in gzip.decompress(path.read_bytes()).splitlines()]
    if rows != build():
        raise ValueError('Frozen assignments are not the matched-case allocation')
    return rows


def isolate_catalog(source, target):
    catalog = json.loads(source.read_text())
    matches = [model for model in catalog['models'] if model.get('slug') == MODEL]
    if len(matches) != 1:
        raise ValueError('Astra 6.3 is missing from the authenticated model catalog')
    model = matches[0]
    if not set(EFFORTS) <= {x.get('effort') for x in model['supported_reasoning_levels']}:
        raise ValueError('One of the experimental reasoning levels is not supported')
    # The published catalog enables tools by model, in addition to CLI feature flags.
    # Match the previous no-tool study profile without changing model ID or context.
    model.update(tool_mode=None, multi_agent_version=None, multi_agent_reasoning_effort=None,
                 experimental_supported_tools=[], apply_patch_tool_type=None, node_repl_disabled=True)
    target.write_text(json.dumps(catalog,ensure_ascii=False)+'\n')
    target.chmod(0o600)
    return model['context_window']


class ExtendedDashboard(Dashboard):
    def publish(self, text):
        self.sync()
        path = self.repo / 'README.md'
        previous = path.read_text().split(MARKER, 1)[0].rstrip()
        path.write_text(f'{previous}\n\n{MARKER}\n\n{text}')
        self.git('add','--','README.md')
        self.git('commit','-q','-m','Update Astra 6.3 experiment progress')
        self.git('push','-q')
        self.last_success = time.monotonic()


def render_astra(db, transport, label, error=None):
    return render(db,transport,label,error,models=(MODEL,),title='## Astra 6.3 추가실험',
                  section='###',raw_branch=RAW_BRANCH,control_path=CONTROL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--dashboard',type=Path,required=True)
    parser.add_argument('--catalog',type=Path,required=True)
    parser.add_argument('--binary',type=Path,required=True)
    options = parser.parse_args()
    version = subprocess.check_output([options.binary,'--version'],text=True,timeout=10).strip()
    if version != SUPPORTED_CLI_VERSION:
        raise ValueError(f'Expected {SUPPORTED_CLI_VERSION}, found {version}')
    dashboard = Dashboard(options.dashboard)
    if dashboard.git('branch','--show-current') != BOARD:
        raise ValueError('Incorrect existing dashboard branch')
    catalog = options.root.parent / 'catalog-no-tools.json'
    context = isolate_catalog(options.catalog,catalog)
    controller(options.root,options.dashboard,catalog,str(options.binary),run_id=RUN_ID,
               assignment_path=MANIFEST,assignment_sha=sha(MANIFEST),assignment_loader=load_assignments,
               board_branch=BOARD,raw_branch=RAW_BRANCH,control_path=CONTROL,
               dashboard_factory=ExtendedDashboard,render_board=render_astra,preflight_model=MODEL,
               profile_extra={'cli_version':version,'context_window':context,
                              'native_catalog_sha256':sha(options.catalog)})


if __name__ == '__main__':
    main()
