Feature: Filling days with the AI

  Rule: The AI's proposal

    # Old: ai_local_codex.py: gather_signal
    # Test: tests/test_parts.py::test_commits_make_sessions_only_on_a_day_without_chats
    Scenario: Work sessions come from messages and computer use
      Given a day has chat messages
      When the day is filled
      Then pauses under 30 minutes are part of a session
      And commits outside the sessions are agents working alone and only tell the client and the title

    # Old: ai_local_codex.py: gather_signal
    # Test: tests/test_parts.py::test_commits_make_sessions_only_on_a_day_without_chats
    Scenario: A day without messages goes by its commits
      Given a day has commits but no chat messages
      When the day is filled
      Then each commit counts as five minutes of work on both sides of it

    # Old: ai_local_codex.py: build_day_prompt
    # Test: tests/test_parts.py::test_the_prompt_has_both_guidebooks
    Scenario: The AI follows the guidebook and the owner's own additions
      Given a guidebook of my own exists
      When the day is filled
      Then the AI is given both, the projects it may use and the titles used lately

    # Old: ai_local_codex.py: run_codex
    # Test: tests/test_parts.py::test_codex_runs_alone_and_gives_its_last_message
    Scenario: The AI runs alone
      Given Codex is installed and signed in
      When the day is filled
      Then it runs in an empty folder, may only read, and does not use my own Codex settings

    # Old: ai_local_codex.py: parse_entries
    # Test: tests/test_parts.py::test_the_answer_is_put_on_half_hours_without_overlaps
    Scenario: Each entry comes with other likely projects and titles
      Given the AI answered
      When the entries are made
      Then each has up to four projects and four titles, the chosen one first

    # Old: ai_local_codex.py: parse_entries
    # Test: tests/test_fill.py::test_an_entry_that_ends_before_it_starts_is_a_bad_answer
    @changed
    Scenario: An entry past midnight
      Given the AI ends an entry before its start
      When the entries are made
      Then it ran on to the next day
      # Now: only 00:00 means midnight, and anything else is a bad answer

    # Old: ai_local_codex.py: parse_entries
    # Test: tests/test_fill.py::test_no_entries_or_a_bad_answer_keep_the_day
    @changed
    Scenario: An unknown project
      Given the AI names a project that is not in the settings
      When the entries are made
      Then that entry was dropped without a word
      # Now: the day is not filled and says why

  Rule: What a fill changes

    # Old: ai_local_codex.py: persist_local_entries
    # Test: tests/test_fill.py::test_a1_a2_fill_makes_drafts_without_the_quiet_hour
    @changed
    Scenario: Filling writes to Kimai
      Given a day has traces
      When I press Fill
      Then the entries went straight to Kimai
      # Now: they are drafts, checked first, and nothing reaches Kimai before Send

    # Old: ai_local_codex.py: _delete_existing_entries
    # Test: tests/test_fill.py::test_a16_a_refill_replaces_only_untouched_drafts
    @changed
    Scenario: Filling one day again
      Given the day already has hours
      When I press Fill day
      Then its hours were deleted from Kimai and written anew
      # Now: only untouched drafts are replaced. Hours in Kimai stay, and time I left out stays out

    # Old: ai_local_codex.py: stream_populate_local_entries_ai
    # Test: tests/test_fill.py::test_filled_days_are_skipped_unless_asked
    Scenario: Filling a week skips days that have hours
      Given some days have hours
      When I fill the week
      Then those days are left alone

    # Old: ai_local_codex.py: stream_populate_local_entries_ai
    # Test: tests/test_fill.py::test_no_entries_or_a_bad_answer_keep_the_day
    Scenario: An answer without entries changes nothing
      Given the day has hours
      When the AI finds no work
      Then the day stays as it was and the page says so

    # Old: ai_local_codex.py: stream_populate_local_entries_ai
    # Test: tests/test_fill.py::test_one_failed_day_does_not_stop_the_others
    Scenario: A failed day does not stop the others
      Given the AI fails on Monday
      When I fill the week
      Then the other days are filled and Monday's fault is told

    # Old: ai_local_codex.py: populatelocalstream
    # Test: tests/test_fill.py::test_one_job_at_a_time_and_cancel_keeps_finished_days
    Scenario: Cancelling keeps the finished days
      Given a week is being filled
      When I press Cancel
      Then the finished days stay

    # Old: none, an agent checked them by hand
    # Test: tests/test_fill.py::test_a4_weekend_waits_for_a_yes
    @changed
    Scenario: Quiet hours, weekends and evenings
      Given a day had quiet hours
      When the day was filled
      Then they were billed until someone took them out
      # Now: they are left out with the reason, and can be added back
