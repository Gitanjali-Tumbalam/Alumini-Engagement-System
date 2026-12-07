*** Settings ***
Documentation    Automates sending a custom bulk announcement email (subject + message) to a selected group of alumni, logging each attempt.
Library          ../libraries/alumni_keywords.py

*** Variables ***
${ALUMNI_IDS}      ${EMPTY}
${SUBJECT}         ${EMPTY}
${MESSAGE}         ${EMPTY}
${RESULT_PATH}     ${EMPTY}
${TRIGGERED_BY}    ${EMPTY}

*** Tasks ***
Send Bulk Announcement Emails
    ${status}=    Run Bulk Announcement    ${ALUMNI_IDS}    ${SUBJECT}    ${MESSAGE}    ${RESULT_PATH}    ${TRIGGERED_BY}
    Should Be Equal As Strings    ${status}    PASS