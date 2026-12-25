# tzdm-sel-v

**Look at [tzdm-central](https://github.com/Takazudo/tzdm-central#readme) first.** It has the index of all tzdm modules, the shared parts and circuits, the common dimensions and rules, and the combined holds. This repository holds only what belongs to tzdm-sel-v.

Three fixed voltages with a slider each, three attenuverters, a left / centre / right switch that sends one channel to MAIN, and an OFFSET input before MAIN. It also switches signals, audio too. For Takazudo Modular (tzdm): Eurorack 3U, 8HP, one board.

Circuit, board and panel are designed and pass their simulated and digital checks. **Physical hold:** nothing is ordered, built or measured.

- Documentation site: https://tzdm-sel-v.zudolab.dev/, **not live yet** ([source](doc/src/content/docs/project/index.mdx), [deployment](circuit/WORKFLOW.md#deployment))
- [Board and panel](hardware/tzdm-sel-v-3u/README.md)
- [Shared hardware and tools](hardware/shared/README.md), with three blocks that other modules can copy
- [Workflow](circuit/WORKFLOW.md)

```sh
pnpm install
pnpm dev                       # documentation site
bash verification/validate.sh  # offline checks
bash verification/kicad.sh     # KiCad 10.0.9 checks
python3 hardware/shared/sim/run.py  # simulation: ngspice 42 and numpy, downloads one model
node verification/browser.mjs  # page screenshots, after pnpm build; needs Playwright
```
