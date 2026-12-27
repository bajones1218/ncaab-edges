# NCAAB Edges

Daily college basketball betting edges generated from efficiency metrics and a machine learning model that improves as results are graded.

## Overview

This repository automatically generates a mobile-friendly HTML page each morning with:

- Ranked value plays (spreads)
- Ranked over/under plays
- Suggested 2-leg and 3-leg parlays
- Current bankroll and true profit/loss tracking
- Historical performance by category

The page is published to GitHub Pages and can be viewed at `https://bajones1218.github.io`.

## Prediction Logic

### Phase 1: Rule-Based (until 20 graded games)

The system uses a projected margin and total derived from:

- Adjusted efficiency margin (AdjEM) difference
- Tempo
- Four factors (eFG%, turnover rate, offensive rebound rate)
- Home court advantage

Only plays with a projected edge of **5+ points** are recommended. Unit sizing scales with the size of the edge.

### Phase 2: Machine Learning Model (after 20 graded games)

Once 20 graded games are available, the system switches to two logistic regression models:

- **Spread model** — predicts the probability that the selected side covers
- **Total model** — predicts the probability that the total goes over

**Features used:**
- Efficiency margin difference
- Tempo difference
- Four-factor differentials (eFG, TOV, ORB)
- Sample size (games played)

The model calculates an edge by comparing its predicted probability to the implied probability from the betting odds. Only plays with a meaningful edge (>5%) are recommended.

The models retrain automatically every time new results are graded.

## Automation

1. An external cron job (cron-job.org) runs every morning at 7:00 AM EST.
2. It sends a `POST` request to the GitHub API to trigger the workflow.
3. The GitHub Action runs `generate_edges.py`, which:
   - Grades any pending plays from the previous day
   - Adds graded games to the training data
   - Retrains the models (once the threshold is met)
   - Generates a new `index.html`
   - Commits and pushes the updated files
4. GitHub Pages updates within a minute.

## Tracking & Profit/Loss

- Recommended plays are saved as pending in `results.json`.
- The next run grades them against final scores from sportsdataverse.
- True profit/loss is calculated using the actual American odds of each play (not flat units).
- Separate trackers are maintained for value plays, over/unders, 2-leg parlays, and 3-leg parlays.
- Bankroll starts at $100 and updates based on realized P/L.

## Files

| File | Purpose |
|------|---------|
| `generate_edges.py` | Main script that fetches data, grades results, trains models, and generates the page |
| `index.html` | Generated mobile-friendly report |
| `results.json` | Performance history, pending plays, and bankroll |
| `training_data.json` | Historical features and outcomes used to train the ML models |
| `.github/workflows/update-edges.yml` | GitHub Action workflow |

## Requirements

The workflow installs:

- `requests`
- `pytz`
- `pandas`
- `numpy`
- `pyarrow`
- `scikit-learn`

An `ODDS_API_KEY` secret must be set in the repository for live odds.

## Notes

- Team name matching uses a normalization function with common abbreviations.
- The system only considers games that tip off on the current day (Eastern time).
- If games exist but none meet the edge threshold, the page displays a clear message.