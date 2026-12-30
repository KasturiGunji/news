# GenAI Radio

A Streamlit prototype for personalized current-affairs audio briefings and quizzes.

## Run on Windows / VS Code

1. Extract this ZIP.
2. Open the `GenAI_Radio_Updated` folder in VS Code.
3. Open Terminal > New Terminal.
4. Install packages:

   ```bash
   pip install -r requirements.txt
   ```

5. Start the website:

   ```bash
   streamlit run app.py
   ```

6. Open the local address shown in the terminal (usually http://localhost:8501).

## API keys

- Add your GNews API key in the sidebar.
- OpenAI API key is optional, but needed for AI ranking, richer explanations, stronger quiz questions and full Hindi/Telugu translation.
- Do not share API keys in chat or commit them to GitHub.

## Modes and features

- Exam Focus Mode searches across national affairs, international affairs, economy, science & technology, environment, and sports & awards.
- My Interests Mode searches up to three selected topics.
- Choose 1, 3, 5, 10 or 15 minutes and select explanation depth.
- News desk and podcast transcript display publisher, publication date and the article URL returned by GNews.
- Quiz questions are generated from selected stories and link to supporting articles.

## Important limitations

- This is a local prototype, not a deployed production service. It does not yet have user accounts, cloud storage, persistent streaks or multi-user hosting.
- GNews plan limits apply. The free plan has a delay, limited article results and non-commercial restrictions. It cannot guarantee last-hour news.
- The source shown is the publisher/source name returned by GNews. The app does not independently prove that a publisher is the original reporter.
- Without an OpenAI API key, the fallback podcast uses the article headline and description; full language translation and detailed AI explanations are not available.
- Always verify important current-affairs facts by opening the linked source article.
