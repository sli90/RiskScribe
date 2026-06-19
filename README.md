# RiskCribe

RiskCribe is a research project on **automated infographic generation** — transforming structured data into clear, compelling visual narratives. It explores how data visualization and AI can work together to produce informative, well-designed infographics with minimal manual effort.

## Overview

Creating effective infographics is time-consuming and requires both data literacy and design skill. RiskCribe investigates methods to automate this process: extracting key insights from data, selecting appropriate visual encodings, and composing them into coherent, readable infographics.

## Features

- Automatically generate infographics from tabular or structured data
- Data-driven selection of charts and visual elements
- Customizable layouts, themes, and styling
- Export to common formats (SVG, PNG, HTML)

## Installation

```bash
git clone https://github.com/sli90/RiskCribe.git
cd RiskCribe
pip install -r requirements.txt
```

## Usage

```bash
python main.py --input data/sample.csv --output figures/
```

## Project Structure

```
RiskCribe/
├── src/            # Core generation and rendering code
├── data/           # Input datasets
├── figures/        # Generated infographics
├── examples/       # Sample inputs and outputs
├── docs/           # Documentation
└── README.md
```

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

## Contact

Maintained by [@sli90](https://github.com/sli90).