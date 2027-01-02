# Cold room monitoring
One reading per freezer per minute, in data/temps.csv.

- An **excursion** is a freezer reading above -15 C for more than 10 minutes in a row. Shorter warm spells are normal (doors being opened).
- A reading of 999.0 means the sensor dropped out. It is not a temperature.
- The length of an excursion is the number of one-minute readings above -15 C; its start is the first of them.
