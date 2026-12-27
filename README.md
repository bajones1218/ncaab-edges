# ncaab-edges

NCAAB Edges
Daily college basketball betting edges based on efficiency metrics and a machine learning model that improves over time.
How It Works
The system generates a mobile-friendly HTML page each morning with:
•  Top value plays (spreads)
•  Top over/under plays
•  Suggested parlays
•  Bankroll and true profit/loss tracking
•  Performance history
Prediction Logic
1.  Current method (until 20 graded games) Uses a rule-based edge calculation from adjusted efficiency margin, tempo, and four factors. Only recommends plays with a projected edge of 5+ points.
2.  Machine learning model (after 20 graded games) Switches to logistic regression models trained on historical results. Separate models for spreads and totals. Features include efficiency difference, tempo, four factors, and sample size. The model compares its predicted probability to the implied probability from the odds and only recommends plays with a meaningful edge.
The model retrains automatically as new games are graded.
Automation
•  The page is updated via a GitHub Action.
•  An external cron job (cron-job.org) triggers the workflow every morning by calling the GitHub API.
•  Results from the previous day are graded and added to the training set.
•  True profit/loss is calculated using the actual odds of each play.
Tracking
•  All recommended plays are stored as pending.
•  The next run grades them against final scores and updates the win/loss counters and bankroll.
•  Historical results are kept in results.json and training data in training_data.json.
Files
•  ￼ — Main script
•  index.html — Generated page
•  results.json — Performance tracking
•  training_data.json — ML training data
•  .github/workflows/update-edges.yml — GitHub Action