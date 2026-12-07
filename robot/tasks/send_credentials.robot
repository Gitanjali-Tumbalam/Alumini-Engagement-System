*** Settings ***
Documentation    Automates sending login credential emails: generates a fresh temp password per selected alumnus, hashes and stores it, forces a password change on next login, and emails their credentials.
Library          ../libraries/alumni_keywords.py

*** Variables ***
${ALUMNI_IDS}      ${EMPTY}
${LOGIN_URL}       ${EMPTY}
${RESULT_PATH}     ${EMPTY}
${TRIGGERED_BY}    ${EMPTY}

*** Tasks ***
Send Alumni Login Credentials
    ${status}=    Run Send Credentials    ${ALUMNI_IDS}    ${LOGIN_URL}    ${RESULT_PATH}    ${TRIGGERED_BY}
    Should Be Equal As Strings    ${status}    PASS