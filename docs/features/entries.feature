Feature: Changing entries by hand

  Rule: New entries

    # Old: views.py, ai_local_codex.py: populateentry, populate_entry_at
    # Test: tests/test_web.py::test_a_new_entry_takes_its_project_and_title_from_the_traces
    @changed
    Scenario: A double-click makes an entry
      Given there are traces around the time
      When I double-click
      Then the AI made an entry in Kimai between its neighbours
      # Now: a draft is made at once from the traces, without the AI

    # Old: home.vue.js of pull request 48
    # Test: tests/test_web.py::test_a_new_entry_takes_its_project_and_title_from_the_traces
    Scenario: An entry without any traces around it takes the project before it
      Given nothing happened around the time
      When I double-click
      Then the entry has the project of the one before it

  Rule: Changing entries

    # Old: views.py: updateentry
    # Test: tests/test_send.py::test_a11_changes_to_kimais_entries_wait_for_send
    @changed
    Scenario: Moving, resizing or renaming
      Given an entry is in Kimai
      When I move it, stretch it, rename it or change its project
      Then Kimai was changed at once
      # Now: the change waits for Send

    # Old: views.py: deleteentry
    # Test: tests/test_send.py::test_a11_changes_to_kimais_entries_wait_for_send
    @changed
    Scenario: Deleting
      Given an entry is in Kimai
      When I delete it
      Then it was gone from Kimai at once
      # Now: the deletion waits for Send and can be undone

    # Old: views.py: updateentry
    # Test: tests/test_send.py::test_a_draft_becomes_an_entry
    @changed
    Scenario: A time typed or dragged is the owner's local time
      Given the computer is in Finland
      When I put an entry at 8:30
      Then it was saved two or three hours later until pull request 48
      # Now: it is saved at 8:30

    # Old: daytimeline.vue.js onMove
    # Test: tests/test_page.py::test_p5_an_entry_is_dragged_and_resized_on_half_hours
    @page
    Scenario: Times snap to half-hours
      Given I drag an entry
      When I let go
      Then its edges go to the nearest half-hour and it is at least half an hour long

    # Old: home.vue.js entriesByDategroup
    # Test: tests/test_page.py::test_p1_a_week_is_shown_with_its_newest_day_first
    @page
    Scenario: Days are listed with the newest first
      Given a week is open
      When I look at it
      Then each day shows its date and its hours in Kimai

  Rule: The page

    # Old: none
    # Test: tests/test_page.py::test_p2_hovering_shows_what_is_there
    @page
    Scenario: Hovering shows what is there
      Given a week is open
      When I hover over a time on a row
      Then I see the entry at that time and the traces within 7 minutes of it

    # Old: none
    # Test: tests/test_page.py::test_p3_clicking_a_row_opens_the_raw_data_of_that_half_hour
    @page
    Scenario: Clicking a row opens its raw data
      Given a day has traces
      When I click a row other than Billed
      Then I see the raw data of that half-hour, with search and a filter for each source

    # Old: none
    # Test: tests/test_page.py::test_p8_what_the_checks_left_out_can_be_added_back
    @page
    Scenario: What the checks left out
      Given a fill left hours out
      When I look at the day
      Then they are striped with the reason, and "Add back" makes them a draft

    # Old: none
    # Test: tests/test_page.py::test_p11_a_warning_asks_again_and_the_hard_limit_refuses
    @page
    Scenario: Sending
      Given there are drafts
      When I press Send
      Then I see what goes to Kimai, and a warning needs a second press

    # Old: none
    # Test: tests/test_page.py::test_p13_failures_are_seen
    @page
    Scenario: Failures are seen
      Given a source failed, a day was not filled or a send got no clear answer
      When I open the week
      Then the page says so on the day and at the top

    # Old: none
    # Test: tests/test_page.py::test_p18_ctrl_and_the_wheel_zoom_around_the_pointer, tests/test_page.py::test_p19_two_fingers_zoom_on_a_phone
    @page
    Scenario: Zooming the timeline
      Given a week is open on a computer or a phone
      When I pinch, or turn the wheel with Ctrl or Cmd
      Then all days zoom together around that time, and the rest of the page does not
