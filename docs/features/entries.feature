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
    # Test: none
    @page
    Scenario: Times snap to half-hours
      Given I drag an entry
      When I let go
      Then its edges go to the nearest half-hour and it is at least half an hour long

    # Old: home.vue.js entriesByDategroup
    # Test: none
    @page
    Scenario: Days are listed with the newest first
      Given a week is open
      When I look at it
      Then each day shows its date and its hours in Kimai
