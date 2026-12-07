import os
import sys
import json
import time
import subprocess

ROBOT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'robot')
TASKS_DIR = os.path.join(ROBOT_DIR, 'tasks')
LOGS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'robot')


def run_robot_task(task_file, variables, triggered_by=None):
    """
    Runs a .robot task file via subprocess (the actual `robot` CLI, so
    Robot Framework's own log.html/report.html/output.xml get generated
    for real -- this is genuine RPA execution, not a simulation).

    task_file: filename inside robot/tasks/, e.g. 'excel_import.robot'
    variables: dict of {VAR_NAME: value} passed as -v NAME:value
    triggered_by: admin_id, passed through as the TRIGGERED_BY variable

    Returns (success: bool, result_data: dict, report_path: str)

    result_data always contains at least these keys (with safe defaults)
    so callers never hit a KeyError, even when Robot Framework itself
    fails to run (not installed, syntax error, timeout, etc.):
        total_rows, added, skipped_duplicates, errors,
        sent_count, failed, generated, emailed_count
    """
    DEFAULT_RESULT = {
        'total_rows': 0,
        'added': [],
        'skipped_duplicates': [],
        'errors': [],
        'sent_count': 0,
        'failed': [],
        'generated': [],
        'emailed_count': 0,
    }

    run_id = str(int(time.time() * 1000))
    out_dir = os.path.join(LOGS_DIR, run_id)
    os.makedirs(out_dir, exist_ok=True)

    result_path = os.path.join(out_dir, 'result.json')

    cmd = [sys.executable, '-m', 'robot', '--outputdir', out_dir]
    all_vars = dict(variables)
    all_vars['RESULT_PATH'] = result_path
    all_vars['TRIGGERED_BY'] = str(triggered_by) if triggered_by else ''

    for key, value in all_vars.items():
        cmd.extend(['--variable', f'{key}:{value}'])

    cmd.append(os.path.join(TASKS_DIR, task_file))

    proc = None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        success = proc.returncode == 0
    except FileNotFoundError:
        # 'robot' command not installed/on PATH
        result_data = dict(DEFAULT_RESULT)
        result_data['errors'] = ["Robot Framework is not installed or not on PATH. Run: pip install robotframework"]
        return False, result_data, None
    except subprocess.TimeoutExpired:
        result_data = dict(DEFAULT_RESULT)
        result_data['errors'] = ["Robot Framework task timed out after 5 minutes."]
        return False, result_data, None

    result_data = dict(DEFAULT_RESULT)
    file_result = {}
    if os.path.exists(result_path):
        try:
            with open(result_path, encoding='utf-8') as f:
                file_result = json.load(f)
        except Exception:
            pass

    result_data.update(file_result)

    if not success and not file_result:
        # Robot ran but the task failed before writing result.json --
        # surface Robot's own stdout/stderr so the real cause is visible
        # instead of a generic message.
        error_output = (proc.stdout or '')[-1500:] or (proc.stderr or '')[-1500:] or "Robot task failed with no output."
        result_data['errors'] = [error_output]

    report_path = os.path.join(out_dir, 'report.html')
    report_rel_path = os.path.relpath(report_path, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    return success, result_data, report_rel_path