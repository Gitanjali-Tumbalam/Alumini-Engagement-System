*** Settings ***
Documentation    Automates computing dashboard analytics (invitations sent per month, email delivery status) from MySQL and saving a snapshot for the dashboard to display.
Library          ../libraries/alumni_keywords.py

*** Variables ***
${RESULT_PATH}     ${EMPTY}
${TRIGGERED_BY}    ${EMPTY}

*** Tasks ***
Generate Dashboard Analytics
    ${status}=    Run Generate Analytics    ${RESULT_PATH}    ${TRIGGERED_BY}
    Should Be Equal As Strings    ${status}    PASS