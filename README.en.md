# Cantilever beam selector

[中文说明](README.md) · [Chinese walkthrough](docs/learn.md) · [Short demo of an earlier build](docs/demo.webm) · [Sample calculation report](docs/comparison40.html)

Which of three rectangular sections gives the lightest beam within a deflection limit? This Windows teaching project turns a supported Chinese description into seven editable inputs. Review the load case and units, compare the sections, then select a row to inspect its 3D geometry, displacement and report. The interface and generated explanations are in Chinese.

![A selected section with the deformed centreline overlaid on the cantilever](docs/overlay.png)

## Try the example

Use PowerShell in the project root with 64-bit Python 3.12. If you already have the project’s `.venv`, skip the first command. Create a new environment on each machine.

```powershell
py -3.12 -m venv .venv
.\run.cmd demo --review
.\run.cmd demo --review --confirm
.\run.cmd demo --limit 0.2
.\run.cmd verify --fresh
```

The command-line example needs only the standard library. The first preview shows the converted values. Confirm after reviewing them. The last command creates a temporary environment without pip, exports a new ZIP, checks its contents and verifies the supplied examples. It leaves your existing environment intact.

The beam is 600 mm long and 20 mm wide. A downward 50 N point force acts at its free end. The elastic modulus is 200 GPa and the density is 7,850 kg/m³.

| Vertical height (mm) | Mass (kg) | Peak bending stress (MPa) | Tip deflection (mm) | Meets 0.5 mm |
|---:|---:|---:|---:|:---:|
| 20 | 1.884 | 22.5 | 1.35 | No |
| 30 | 2.826 | 10 | 0.4 | Yes |
| 40 | 3.768 | 5.625 | 0.16875 | Yes |

**30 mm wins at 0.5 mm.** Selecting 40 mm for inspection shows the extra 0.942 kg without changing the recommendation. Tightening the limit to 0.2 mm makes 40 mm the only feasible choice. At 0.1 mm no candidate qualifies. Equality counts. The comparison uses fractions derived from the reviewed decimal inputs before rounding for display.

To reuse a local ZIP, preview the change below, then repeat the command with `--confirm`. The program checks the old bundle, retains the six other inputs and changes only the limit. It keeps no command-line history. A failed check stops the update.

```powershell
.\run.cmd demo --previous docs\beam40.zip --review "把上一组的挠度上限改为 0.2 mm。"
```

## Start the web app

For a full development setup, install the pinned versions from a trusted local directory of compatible wheel packages. The repository does not include wheels. If an online installation is appropriate on your own machine, omit `--no-index --find-links .\wheelhouse`. For the UI alone you can use `-r requirements.txt` in place of the lock file. This allows version ranges and omits the test tools.

```powershell
.\.venv\Scripts\python.exe -m pip install --no-index --find-links .\wheelhouse --only-binary=:all: -r requirements-win312.lock
.\run.cmd doctor
.\run.cmd web
```

Open http://127.0.0.1:8501 manually. Use `.\run.cmd web --port 8502` if needed. Stop with Ctrl+C. The launcher uses the project interpreter and disables automatic file watching. Restart after editing code.

1. Choose **解析到表单** to parse the default request. Review the seven values and their sources. **确认并计算** runs the comparison.
2. Select 40 mm in the results. **打包下载 ZIP** saves the HTML report, signed CSV displacements and, when supported, an experimental STEP solid for the selected height.
3. Enter `把上一组的挠度上限改为 0.2 mm。` in the same session. Parse and confirm again. Reloading clears the session. You can restore a checked ZIP and review it before recalculating.

## Reproduce and inspect

| PowerShell command | What it checks |
|---|---|
| `.\run.cmd doctor` | Compares installed versions against the full Windows development snapshot. Missing test tools count as differences. |
| `.\run.cmd core` | Runs pytest without Streamlit or Plotly tests when loopback is restricted. |
| `.\run.cmd test` | Runs the full pytest suite with a 95-second timeout. |
| `.\run.cmd verify --clean --browser` | Copies source, tests and sample files into a temporary directory, reuses the interpreter, runs pytest, numerical checks, local Chrome interactions and artifact checks. Omit `--browser` to skip Chrome. |
| `.\run.cmd verify --clean --mixed` | Adds 2,400 shuffled Chinese inputs with different units, 61,573 sections and a randomly selected view per ZIP. The default pytest suite includes the first 80 cases. |
| `.\run.cmd verify --wheelhouse .\wheelhouse` | Builds a fresh environment, checks the standard-library workflow, installs pinned dependencies offline, checks package consistency and runs the full verification without Chrome. |

Inspect the [sample ZIP](docs/beam40.zip) without installing UI packages.

```powershell
.\.venv\Scripts\python.exe -X utf8 -S report_check.py docs/beam40.zip --details
```

Expect a 30 mm recommendation, a 40 mm view, and a signed tip displacement of −0.16875 mm. An independent calculation in SI units uses Simpson integration and virtual work to check the candidates and all 101 displacement samples. The STEP checker reconstructs this exporter’s solid and checks its volume. External CAD import remains unverified.

For a local transfer, run `.\.venv\Scripts\python.exe -X utf8 -S source_pack.py`. Extract the resulting `copilot-source.zip` into an empty folder and create a new virtual environment there. The archive includes source, tests, guides and demo assets. Bring your own Python installation and compatible dependency wheels. Only result ZIPs such as `beam40.zip` can be loaded into the web form.

## Scope and evidence

On 27 December 2026 the Windows x64 development environment passed 1,117 pytest cases under CPython 3.12.16. The Chinese walkthrough includes 39 executable examples. A fixed-seed audit checked 6,000 input sets, including 3,221 accepted cases and 2,779 expected range rejections. Local headless Chrome covered interaction, file downloads and print layout.

- The default parser uses local rules. For the [sample request](docs/model-prompt.txt), open 离线标注 and choose 用近邻建议解析, or add `--suggest` to `demo --review` with the sample text. A local nearest-neighbor classifier compares adjacent character pairs against 33 examples. Check each suggestion before confirming. The 256 synthetic combinations test close paraphrases only.
- Run `.\.venv\Scripts\python.exe -X utf8 -S local_tags.py` for an internal coverage check. When all examples with the same normalized character pairs were withheld together, the classifier labeled only 4 of 24 valid phrases correctly, abstained on 20 and rejected all 9 out-of-scope phrases. These examples informed development.
- Separately, a trusted callback can label existing quantities in a JSON request. Python validates the response and performs unit conversion, calculation and ranking. The [mock reply](docs/model-reply.json) demonstrates the interface. No language model or API key is required.
- The model assumes a uniform solid rectangular cantilever, fixed on the left, with linear elasticity and small deflections. It neglects self-weight, shear deformation and local connection effects. Stress is reported for comparison. Only deflection determines eligibility. This exercise provides no approval for production or safe use.
- The [Windows verification notes](docs/windows.md) distinguish a fresh standard-library run, a local installation rehearsal and a separate-machine test. Only local results are available. The version snapshot pins package versions without authenticating the distribution files.
