# Agent instructions

To set up a robot, follow [skills/nxs-set-up-robot/SKILL.md](skills/nxs-set-up-robot/SKILL.md) from a person's words about their cameras and sensors to a rig that runs.

To generate a personality for a sensor, follow [skills/nxs-generate-personality/SKILL.md](skills/nxs-generate-personality/SKILL.md). It is a complete instruction set, datasheet in, checked personality out. A sensor on a pod's mikroBUS socket takes its click reference: probe, configure, measure loop, offline compile, upload, hardware checks. An image sensor on a camera pod or a camera connector takes its cam reference: datasheet and vendor setting file in, facts file, behaviour class and register tables out.

Ground rules for any agent working in this tree:

- Deterministic steps live in the `nxs` CLI (`nxs compose`, `nxs describe`, `nxs <node> run <program>`, ...). Drive the CLI and never reimplement its steps.
- Camera bring-up hooks live in the NXS Hubs, and a sensor's program in its cam personality. Drive the actions (`nxs up`, `nxs describe <port>`, `nxs <camera> set`, ...) and never poke sensor or SerDes registers by hand. Put chip knowledge in an NXS Hub or a cam personality, never in `nxs/camera/` code.
- Click personality files under `nxs/click_personalities/` are generated artifacts. Regenerate them through the skill instead of hand-editing.
- The tests live in the private repository. A standalone checkout is checked with `pip install -e '.[cyphal]'` and `nxs --version`.
