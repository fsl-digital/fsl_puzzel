# FSL Puzzel Matching

A 3 x 3 sliding-block puzzle built with Streamlit. Players enter their name, rebuild a
picture from the `photo/` folder, and get a place on the leaderboard.

## Run locally

```
pip install -r requirements.txt
streamlit run app.py
```

Without Google credentials, scores are saved to `leaderboard.csv` next to the app.
That file is in `.gitignore` because it holds players' IP addresses and locations.

## Photos

Every `.png`, `.jpg`, `.jpeg` or `.webp` file in `photo/` is used. Each new game picks
one at random.

## Leaderboard in Google Sheets

When the app finds Google credentials in Streamlit secrets, it saves every solve to a
Google Sheet instead of the CSV, so scores survive restarts and redeploys. Each row
holds the date and time, name, moves, photo, IP address, city, region and country.

### 1. Create a service account

1. Go to <https://console.cloud.google.com/> and create a project (or pick one).
2. Open **APIs & Services > Library** and enable the **Google Sheets API** and the
   **Google Drive API**.
3. Open **IAM & Admin > Service Accounts**, click **Create service account**, give it
   a name (for example `fsl-puzzel`) and finish. It needs no roles.
4. Open the new service account, go to **Keys > Add key > Create new key > JSON**.
   A `.json` file downloads. Keep it private and never commit it.

### 2. Create the sheet

1. Create a new, empty Google Sheet (for example "FSL Puzzel Leaderboard").
2. Click **Share** and share it with the service account's email address
   (`...@....iam.gserviceaccount.com`, found in the JSON as `client_email`) as **Editor**.
3. Copy the sheet's URL.

The app writes to the first tab and adds the header row itself.

### 3. Add the secrets

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill it in with
the sheet URL and the values from the JSON key file. `secrets.toml` is in `.gitignore`.

On **Streamlit Community Cloud**, don't upload the file. Instead open the app's
**Settings > Secrets** and paste the same contents there.

### Notes

- Leading `=`, `+`, `-` or `@` in a name is stored as plain text, never as a formula.
- The leaderboard is re-read from the sheet at most every 30 seconds (and right after
  each new score), to stay within Google's read limits.
- If Google can't be reached, the player sees a short message and the game carries on.
- The sheet contains personal data (IP addresses and locations). Share it only with
  people who need it.
