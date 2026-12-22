# Configuration

| File | Purpose |
|---|---|
| `config/config.yaml` | storage, LLM, generation and folder settings |
| `config/programmes.yaml` | programme registry — reference document per programme |
| `config/equipment.yaml` | **the kit you own** — bars, plates, dumbbells |

Environment overrides: `PT_CONFIG`, `PT_PROGRAMMES_CONFIG`, `PT_EQUIPMENT_CONFIG`.

`config/equipment.yaml` is the one to get right. It is not advisory — Python rounds every prescribed weight to something buildable from it, and a missing or malformed file means **no equipment awareness at all**, so weights that are not loadable can reach Strong. See [Equipment rounding](#equipment-rounding).
