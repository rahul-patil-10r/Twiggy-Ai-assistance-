# Twiggy Genie & MCP

AI-powered food ordering assistant (**Genie**) and remote **MCP Server** built for the Twiggy food delivery hackathon across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).

## Project Status

- **Phase 1 (Dataset Audit & Setup)**: In progress
  - Full exploratory data analysis completed in [`data_analysis.ipynb`](data_analysis.ipynb).
  - Dataset files live in [`Data/`](Data/).
  - Environment template available in [`.env.example`](.env.example).

## Setup

1. Copy `.env.example` to `.env` and fill in your local secrets/API keys:
   ```bash
   cp .env.example .env
   ```
2. Create/activate the Python virtual environment (`.venv`) and install dependencies (coming in Phase 2+).

> Never commit `.env` or secrets to Git.
