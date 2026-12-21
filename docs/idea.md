I'm building  a personal trainer AI agent that can automatically build my next Jacked & Tan 2.0 workout in the CSV format accepted by the Strong workout app. My current manual process is quite tedious:
- Fill in an Excel spreadsheet with numbers (having to do manual work to figure out what the next weight for each exercise should be)
- Start a new workout in the Strong workout app using the template for the given J&T day, and copy the numbers across one by one.

I'd like this process to be much easier, with AI and Python working together to identify what my next workout should be, populating a String workout app CSV and uploading it to my Google Drive for easy import into Strong.

The architecture is Open WebUI, OpenRouter, and a Python FastAPI backend.

Whenever I ask for a workout then the agent is passed:
- A .md file explaining J&T 2.0 (its scheduling, progression etc)
- A list of the weights that I have in my gym (adjustable dumbbell increments and barbell plates)
- The last 20 workouts (in a yaml format, one exercise per row) including any notes and feedback I left "this was hard", "back felt sore so skipped AMRAP deadlift"
- A string telling it the last J&T workout I completed (e.g. Week 2 Day 4)
- The empty Strong CSV template, with instructions on which fields are mandatory and which should be skipped
- A prompt explaining what's available to it and what it's expected to produce

---

The current architecture doesn't work. The LLM cannot reliably perform maths given lots of different information, or reliably generate a CSV. Instead we need to pivot in a fairly major redesign.

It should use AI to populate the spreadsheet (with a FastAPI call uploading it to Google Drive), but I'm finding it very poor even with relatively expensive agents like Sonnet 4.5. It regularly gets confused about the length of each row in CSV, will often choose numbers that aren't possible (bad weight increments) and ultimately has a poor understanding of J&T and will heavily hallucinate and place unexpected exercises.

1. I pass the LLM my last 20 workouts and ask it to figure out a difficulty modifier for the next one based on only the notes left in the workout app. This modifier scores each exercises 1-5 based on how hard I should push myself (where 1 is "skip it" and 5 is "go 5% harder than expected")
2. Python generates the next workout - I have fully coded the J&T 2.0 ruleset, instructed it to round to my nearest available weight etc and it takes account of the difficulty modifier
3. Python uploads the workout to Google Drive


Re-scope the code to do this.

It's sounding like AI is barely relevant or useful here.
