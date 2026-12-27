"""Run the workspace memory renderer with a minimal DOM and synthetic data."""

import shutil
import subprocess

import pytest

from tracecraft.workspace_ui import JS


@pytest.mark.skipif(not shutil.which("node"), reason="JavaScript runtime required")
def test_memory_distinguishes_failure_and_lists_all_sources():
    dom = """
const home = {warnings: [], threads: [], decisions: [
  {key: 'a', value: 'same', kind: 'failure', state: 'candidate', source: 'first',
   sources: ['first', 'second']},
  {key: 'b', value: 'same', kind: 'decision', state: 'candidate'},
  {key: 'c', value: 'same', state: 'confirmed'}
]};
function el(tag, cls, ...children) {
  return {children, get childElementCount() {return children.length},
          append(...more) {children.push(...more)}};
}
const span = (s) => s;
const button = (s) => s;
const visible = x => typeof x === 'string' ? x : x.children.map(visible).join(' ');
const $ = () => ({replaceChildren(heading, rows) {
  rows.children.forEach(row => console.log(visible(row)));
}});
"""
    renderer = JS[JS.index("function memoryStatus(") : JS.index("function renderDetails(")]
    output = subprocess.check_output(
        ["node", "-e", dom + renderer + "\nrenderMemory();"], text=True, timeout=5
    )
    failure, decision, confirmed = output.splitlines()
    assert "Failed approach" in failure and "Candidate" in failure
    assert failure.count("first") == failure.count("second") == 1
    assert "Decision" in decision and "Candidate" in decision and "Failed" not in decision
    assert "Confirmed" in confirmed and "Candidate" not in confirmed
