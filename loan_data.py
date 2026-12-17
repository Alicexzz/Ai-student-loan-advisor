# Federal loan rates and rules used by the app.
# Rates change every July 1, so this needs to be updated each year.

SOURCE = ("U.S. Dept. of Education, FSA Electronic Announcement GENERAL-26-33 "
          "and studentaid.gov - loans first disbursed July 1, 2026 - June 30, 2027")

FEDERAL_RATES_2026_27 = {
    "Direct Subsidized (undergraduate)": {"rate": 6.52, "fee": 1.057},
    "Direct Unsubsidized (undergraduate)": {"rate": 6.52, "fee": 1.057},
    "Direct Unsubsidized (graduate/professional)": {"rate": 8.07, "fee": 1.057},
    "Direct PLUS (parents)": {"rate": 9.07, "fee": 4.228},
}
