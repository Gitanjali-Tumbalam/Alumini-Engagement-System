*** Settings ***
Documentation    Automates sending a composed, personalized invitation email (with variable substitution and PDF attachment) to a specific list of alumni for one event.
Library          ../libraries/alumni_keywords.py

*** Variables ***
${ALUMNI_IDS}      ${EMPTY}
${EVENT_ID}        ${EMPTY}
${SUBJECT}         ${EMPTY}
${BODY}            ${EMPTY}
${RESULT_PATH}     ${EMPTY}
${TRIGGERED_BY}    ${EMPTY}

*** Tasks ***
Send Composed Invitation Emails
    ${status}=    Run Send Composed Emails    ${ALUMNI_IDS}    ${EVENT_ID}    ${SUBJECT}    ${BODY}    ${RESULT_PATH}    ${TRIGGERED_BY}
    Should Be Equal As Strings    ${status}    PASS