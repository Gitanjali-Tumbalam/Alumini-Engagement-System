*** Settings ***
Documentation    Automates the event invitation workflow: generates a personalized PDF invitation per selected alumnus for a given event, optionally emails it as an attachment, and logs an invitations row per alumnus.
Library          ../libraries/alumni_keywords.py

*** Variables ***
${ALUMNI_IDS}       ${EMPTY}
${EVENT_ID}         ${EMPTY}
${SEND_EMAIL}       false
${RESULT_PATH}      ${EMPTY}
${TRIGGERED_BY}     ${EMPTY}

*** Tasks ***
Generate And Send Event Invitations
    ${status}=    Run Event Invitation    ${ALUMNI_IDS}    ${EVENT_ID}    ${SEND_EMAIL}    ${RESULT_PATH}    ${TRIGGERED_BY}
    Should Be Equal As Strings    ${status}    PASS