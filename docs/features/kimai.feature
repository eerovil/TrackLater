Feature: Kimai

  Rule: Reading

    # Old: timemodules/kimai.py: Parser.get_entries
    # Test: tests/test_send.py::test_more_than_one_page_and_running_entries
    Scenario: Entries that have ended are shown
      Given Kimai has entries on many pages and one still running
      When they are read
      Then all but the running one are shown

    # Old: timemodules/kimai.py: Parser.get_entries
    # Test: tests/test_send.py::test_a_project_the_settings_do_not_know_keeps_its_own
    @changed
    Scenario: Projects the settings do not name
      Given an entry is on another customer's project
      When it is read
      Then it was shown without a project
      # Now: it shows its customer, and counts in the day's hours

  Rule: Writing

    # Old: timemodules/kimai.py: to_kimai_time
    # Test: tests/test_send.py::test_a14_the_days_the_clocks_change
    Scenario: Times are given as local time
      Given an entry is from 1 to 5 on a day the clocks change
      When it is written and read back
      Then it is still from 1 to 5

    # Old: timemodules/kimai.py: Parser._activity_id_for
    # Test: tests/test_send.py::test_without_a_set_activity_the_projects_first_one_is_used
    Scenario: Kimai needs an activity
      Given the settings name no activity for the client
      When an entry is written
      Then the project's first visible activity is used

    # Old: timemodules/kimai.py: Parser._project_id_for
    # Test: tests/test_send.py::test_what_kimai_refuses_is_a_draft_again_with_the_reason
    Scenario: A project Kimai does not have is refused
      Given the project was removed from Kimai
      When an entry is written
      Then nothing is written and the reason is shown

    # Old: timemodules/kimai.py: Provider.request
    # Test: tests/test_send.py::test_a7_a_lost_answer_is_settled_by_the_next_read
    @changed
    Scenario: No answer from Kimai
      Given Kimai took the entry but its answer was lost
      When the entry is written
      Then it was missing from the page, and trying again made a second one
      # Now: the next read of Kimai finds it, and it is never sent twice on a guess

  Rule: Access

    # Old: views.py: getsettings
    # Test: tests/test_send.py::test_a18_no_answer_holds_the_key
    @changed
    Scenario: The settings
      Given the page is open
      When it asks for the settings
      Then it got all of them, the keys too
      # Now: it gets only projects and limits

    # Old: __init__.py run
    # Test: tests/test_web.py::test_it_listens_on_this_computer_only
    @changed
    Scenario: Who can open it
      Given TrackLater is running
      When someone opens it
      Then anyone who reached the port could use it
      # Now: it listens on its own computer only, and a private proxy lets the owner in
