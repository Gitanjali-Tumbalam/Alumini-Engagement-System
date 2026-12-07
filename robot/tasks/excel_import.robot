*** Settings ***
Documentation    Automates alumni Excel import: reads the file, validates rows, checks duplicates, generates and hashes a temp password per new alumnus, inserts into MySQL, and logs the outcome.
Library          ../libraries/alumni_keywords.py

*** Variables ***
${FILEPATH}       ${EMPTY}
${RESULT_PATH}    ${EMPTY}
${TRIGGERED_BY}   ${EMPTY}

*** Tasks ***
Import Alumni Excel File
    ${status}=    Run Excel Import    ${FILEPATH}    ${RESULT_PATH}    ${TRIGGERED_BY}
    Should Be Equal As Strings    ${status}    PASS