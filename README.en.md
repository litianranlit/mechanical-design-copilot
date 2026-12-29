# Mechanical Design Copilot · Cantilevers and stepped shafts

A local Python application for comparing beam sections and shaft designs from Chinese inputs. It screens candidates, checks bearing life and fatigue, and exports models and calculation reports. Optional Qwen3-4B assists with input interpretation and explanations.

[中文说明](README.md) · [One-page case study, Chinese](docs/shaft-case.pdf) · [Offline interactive example, Chinese](docs/shaft-case.html) · [Raw results](docs/rotor-review.csv)

![Stepped shaft with two hubs and a 300 mm bearing span](docs/shaft-layout.svg)

## When the beam model passes but the solid model fails

For a 7.5 kW shaft at 1,100 rpm, 117 of 181 diameters passed the initial screen. At the lightest candidate, **28.4 mm**, the beam model predicted **0.14539 mm** of hub displacement in load case 2. The refined solid model with keyways predicted **0.15574 mm**, above the 0.15 mm limit.

Download the [HTML file](docs/shaft-case.html) with **Download raw file** and open it locally. Select case 2 and compare 28.4, 28.7 and 28.8 mm. The page replays 60 recorded checks across five diameters, three load cases and four solid meshes. The two keyed meshes disagree at 28.7 mm. At 28.8 mm all four meshes pass the displacement and twist screens across the three cases, with only about 0.00013 mm of displacement margin. Geometry, load transfer and discretization differ across the models. The result still needs convergence and boundary-condition checks.

**Shaft assemblies and finite elements**　Open `?part=rotor` on the local web app or run `py -3.12 -X utf8 -S launcher.py rotor` to preview the inputs. Append `--confirm --fine` after reviewing them. The standard library covers radial bearing selection, rotating bending fatigue, layout, beam elements and a reproducible [design package](docs/rotor-study.zip).

For 3D analysis and [multi-solid STEP](docs/rotor-30.step), install `.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-simulation.txt` after the web setup below. Run `.\run.cmd rotor --confirm --scan-assembly --comparison review.csv` to reproduce the [comparison](docs/rotor-review.csv). The [worked example](docs/rotor.md) shows why a 28.4 mm shaft that passes the beam screen exceeds the hub displacement limit with a solid model. The two solvers use Hex8 elements for the blank and Tet10 elements for the shaft with its nominal keyways. See the [exploded view](docs/rotor.png) and [simulation](docs/rotor-solid.png).

For teaching and preliminary comparison only. The fatigue example extrapolates an assumed S–N curve. Bearing ratings cover individual radial bearings. The single-shaft solid models omit contact and transients. The transient assembly model adds hubs and idealized supports. Tooth strength and manufacturing tolerances remain outside these models.

**Quick start on Windows x64**　Install Python 3.12, unpack the [source ZIP](https://github.com/litianranlit/mechanical-design-copilot/archive/refs/heads/main.zip) and open PowerShell in the folder containing `run.cmd`. Dependency installation needs access to a package index. No model or API key is required.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-win312.lock
.\run.cmd web
```

Open the local URL printed by the launcher. Choose 打开阶梯传动轴设计 → 载入直齿轮正反转示例 → 确认并校核传动轴. In the [spur gear example](docs/gears30.html), two gears on a common shaft each mesh with an external gear. Reversing torque reverses the tangential forces while the radial forces still point away from the mating gears. The 30 mm shaft meets the example constraints. See the [force components and results](docs/gears30.csv). Gear tooth geometry, tooth strength and service life are outside the model.

The separate [static shaft walkthrough](docs/shaft.md) covers two supports, signed transverse forces at two hubs, transmitted torque and up to eight load combinations. The default static exercise selects a 28 mm shaft body from nine sizes. A 0.1 mm search gives 26.6 mm. The [power and parallel key example](docs/drive32.html) also checks nominal key shear and bearing pressure. The [static STEP blank](docs/shaft28.step) has no keyways. This static exercise omits stress concentration, fatigue, vibration and manufacturing details. All values are teaching assumptions.

The cantilever selector also supports explicit simultaneous downward loads. Enter nonnegative factors for each base case and a separate deflection limit per combination. The [worked example](docs/combined231.html) keeps 17 of the 45 designs that passed the separate cases.

Download the [complete shaft example](docs/gear-kit.zip) to inspect the STEP and STL blank, DXF profile, separate key, report, CSV files and [gear force diagram](docs/gear-forward.svg). The shaft page can reload the original ZIP after regenerating its contents. Open `shaft.html` for the report alone. The check verifies reproducibility under the stated assumptions. It does not certify the design.

To preview the same design with Python 3.12 and only its standard library, run `python -X utf8 -S launcher.py shaft --example gears`. Check the assumptions and repeat with `--confirm --fine` for the ranking and the 0.1 mm grid result. Append `--zip example.zip` to save a new archive. Messages and natural-language commands use Chinese.

Which of three rectangular sections gives the lightest beam within a deflection limit? This Windows teaching project turns a supported Chinese description into seven editable inputs. Review the load case and units, compare the sections, then select a row to inspect its 3D geometry, displacement and report. The interface and generated explanations are in Chinese.

![A selected section with the deformed centreline overlaid on the cantilever](docs/overlay.png)

## Further shaft studies

The [curved assembly study](docs/quadratic.md) uses rational 27-node hexahedra with circular cylindrical boundaries. Run `.\run.cmd rotor --confirm --quadratic --load-scale 4 --machine-check both --machine-zip curved.zip` to reproduce the [time and angular study](docs/quadratic.zip). Use `--adapt-rounds 3 --adapt-directions` in place of `--machine-check both` for the [axial and radial study](docs/quadratic-adaptive.zip). The example passes two consecutive circumferential checks at 5%. Local plastic strain still changes appreciably near a hub edge. The reported local to nominal stress ratio includes contact and plasticity and should not be used as an elastic design factor.

The [adaptive assembly study](docs/adaptive.md) selects axial intervals and radial layers from the computed plastic strain field. Run `.\run.cmd rotor --confirm --load-scale 4 --adapt-angle --machine-zip adaptive.zip` to reproduce the [24-sector study](docs/adaptive.zip). Use `--adapt-sectors 32` for an additional circumferential check. From 24 to 32 sectors the peak strain changed by 5.97% and its volume integral by 14.11%. Both remain above the default 5% threshold.

The [transient assembly study](docs/machine.md) connects the stepped shaft, two hubs and both supports in one 3D system with friction, heat feedback and J2 plasticity. Run `.\run.cmd rotor --confirm --machine-zip machine.zip` with the simulation dependencies installed. The [overload example](docs/machine.zip) is for numerical study only. Keys and bearing internals are idealized.

Add `--machine-check time` to halve each time interval along the original load path. Use `--machine-check mesh` to compare grid levels 2 and 4, or `--machine-check both` for two independent reruns. The ZIP includes a comparison table and the additional histories. In the fourfold load example, peak accumulated plastic strain dropped by 44.6% on the finer grid. Two resolutions alone cannot establish convergence.

The [advanced shaft study](docs/advanced.md) adds local nonlinear 3D shaft–hub contact, steady thermal stress, gyroscopic critical speeds and an iterative Gaussian-process search. Install `requirements-simulation.txt`, then run `.\run.cmd rotor --confirm --optimize --advanced-zip study.zip`. An optional local Qwen model can choose a trial from a shortlist. The solver checks each candidate across the load cases and rechecks a finalist on another contact mesh. Explore the [worked example](docs/advanced.zip), [thermal cutaway](docs/thermal.png) and [Campbell diagram](docs/campbell.png). These are educational local models with prescribed heat loads and cold-state rotor properties.

The [assembly dynamics example](docs/dynamics.md) covers two unilateral shaft–hub interfaces, axial clamping and separation, transverse modes and synchronous imbalance response. Run `.\run.cmd rotor --confirm --dynamics` with NumPy installed. The [sample ZIP](docs/motion.zip) includes an HTML report, input files and CSV tables. This reduced model omits full 3D contact, bearing internal preload and gyroscopic effects.

[中文说明](README.md) · [Chinese walkthrough](docs/learn.md) · [Short demo of an earlier build](docs/demo.webm) · [Sample calculation report](docs/comparison40.html)

## Select a material, section and dimensions together

To try the [three-case example](docs/load-cases.md), choose 载入三工况教学示例 in the joint selector, then 确认并联合选型. Of 231 designs, 52 meet all three deflection limits and 45 also meet the specified bending yield factor. The example uses hypothetical material properties. See the [per-case results](docs/cases231.html) and [full CSV](docs/cases231.csv).

Run `.\run.cmd web`, open the local URL, enable 材料与截面联合选型 and press 确认并联合选型. The [worked example](docs/portfolio.md) evaluates three reference materials and five section types across 693 combinations. It retains 111 feasible designs. The lightest is a 20 × 39 mm steel I-section with a 2 mm web and flanges at 0.7065 kg. Circular sections use their diameter for both axes. Use 净宽上限 to bound installation width across all shapes.

Ask 为什么不选铝合金 to see how a material swap changes mass and deflection. Ask 细化尺寸 to search a 0.1 mm grid for minimum mass and minimum deflection. Download a [replayable decision sheet](docs/joint693.html), [full CSV](docs/joint693.csv), [DXF section](docs/joint693.dxf) or [STL solid](docs/joint693.stl). The engineering calculations run locally with or without the optional language model.

## Generate new sections

Confirm the default example and send `生成5个方案，宽18、20、22 mm，高20到40 mm，质量不超过3 kg，刚度优先` in the chat. With a 1 mm increment, the planner evaluates 63 sections and finds 13 within both limits. For stiffness it selects 18 × 35 mm. For minimum mass it selects 18 × 29 mm. The balanced choice is 18 × 32 mm.

You can also start without predefined heights. Review the six beam and load inputs before generation. Enter specific widths to explore alternatives to the original width. The planner ranks only the evaluated grid. Its checks cover tip deflection, an optional mass budget and basic geometry exclusions. Stress is informational. See the [selection guide](docs/planner.md) and [example result](docs/planner.png).

Use the dedicated HTML decision sheet to retain the search settings and ranking. Uploading it runs a local replay before restoring the search. Applying a design replaces the width and height list in one undoable step. Confirm it to inspect the 3D model and standard report.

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

The [pre-calculation sketch](docs/review.png) shows the load direction and the first candidate. After confirmation, expand **改变挠度上限，哪种截面最轻？** to see [which limits favor each section](docs/limits.png). Choose a breakpoint and review it before recalculating. At 0.4 mm the 30 mm section still qualifies. At 0.16875 mm only the 40 mm section qualifies. If a displayed deflection rounds down, the program offers the smallest representable input that actually passes the exact comparison.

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

Use **对话修改参数** to edit the current form over several turns. Try `改成 25 mm`, then reply `宽度` when prompted. To increase the load, send `载荷增加 10` followed by `N`. Use **撤回上句** to undo or **新建对话** to start with empty fields. Review the changes before calculating again. Up to 12 turns are kept in this session. Manual sidebar edits, re-parsing and reloading end the conversation.

After confirming a calculation, ask `为什么推荐30 mm？` or `质量不超过3 kg，怎么减小下挠？`. Open **设计助手** under the selected height to [compare the current options and a trial section](docs/advisor.png). For the default beam, the second question produces a 31 mm trial on a 1 mm grid. Adding a trial requires confirmation. The original report continues to rank eligible candidates by mass. The local model selects and orders verified statements, while Python calculates and checks all figures.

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

Expect a 30 mm recommendation, a 40 mm view, and a signed tip displacement of −0.16875 mm. An independent calculation in SI units uses Simpson integration and virtual work to check the candidates and all 101 displacement samples. The STEP checker reconstructs the exported solid and checks its volume. Gmsh 4.13.1 also imported both beam STEP samples through OpenCASCADE and generated volume meshes. See the [verification notes](docs/validation.md).

For a local transfer, run `.\.venv\Scripts\python.exe -X utf8 -S source_pack.py`. Extract the resulting `copilot-source.zip` into an empty folder and create a new virtual environment there. The archive includes source, tests, guides and demo assets. Bring your own Python installation and compatible dependency wheels. The web form accepts result ZIPs such as `beam40.zip` and replayable HTML decision sheets.

## Scope and evidence

On 28 December 2026 the [shaft bundle snapshot](https://github.com/litianranlit/mechanical-design-copilot/commit/31a9c069b5f0dad1fabc931198d1971a1887f212) passed 1,871 pytest cases in a fresh Windows x64 environment with CPython 3.12 and 40 pinned dependencies installed from local wheels. Fixed-seed audits covered 6,000 numeric cases and 2,400 multi-candidate examples. Headless Chrome covered interaction, file downloads, reloading and print layout.

- The default parser uses local rules. For the [sample request](docs/model-prompt.txt), open 离线标注 and choose 用近邻建议解析, or add `--suggest` to `demo --review` with the sample text. A local nearest-neighbor classifier compares adjacent character pairs against 33 examples. Check each suggestion before confirming. The 256 synthetic combinations test close paraphrases only.
- Run `.\.venv\Scripts\python.exe -X utf8 -S local_tags.py` for an internal coverage check. When all examples with the same normalized character pairs were withheld together, the classifier labeled only 4 of 24 valid phrases correctly, abstained on 20 and rejected all 9 out-of-scope phrases. These examples informed development.
- Separately, a trusted callback can label existing quantities in a JSON request. Python validates the response and performs unit conversion, calculation and ranking. The [mock reply](docs/model-reply.json) demonstrates the interface. No language model or API key is required.
- For optional [local Qwen3-4B inference](docs/local-model.md), select 载入 AI 示例 and then 本地 AI 解析. Check the dimensions before confirming. The local process exits after each request. Weights and runtime binaries are separate from the source archive.
- The model assumes a uniform cantilever, fixed on the left, with a downward tip load, linear elasticity and small deflections. The joint selector can check up to five additional independent downward load cases, each with one point force or a full-span distributed load. It can screen for nominal bending yield using user-supplied strengths, mass and clearance limits. It omits simultaneous load combinations, self-weight, shear deformation, buckling, fatigue and connection effects. This teaching exercise provides no approval for production or safe use.
- The [Windows verification notes](docs/windows.md) distinguish a fresh standard-library run, a local installation rehearsal and a separate-machine test. Only local results are available. The version snapshot pins package versions without authenticating the distribution files.
