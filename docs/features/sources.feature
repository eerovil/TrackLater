Feature: Reading the traces of a day

  Rule: Chats

    # Old: timemodules/claude.py: Parser.get_messages
    # Test: tests/test_sources.py::test_typed_messages_with_their_client
    Scenario: A message typed to Claude Code is a trace of its folder's client
      Given a chat was run in a client's folder or in one of its repositories
      When I typed a message in it
      Then the message is shown on that client's colour
      And every ~/.claude* account is read

    # Old: timemodules/claude.py: line_prompt
    # Test: tests/test_sources.py::test_a_message_sent_while_the_agent_worked_counts
    Scenario: A message typed while the agent was working counts too
      Given the agent was busy
      When I sent it a message
      Then the message is shown at the time I sent it

    # Old: timemodules/claude.py: DECK_PREFIXES, prompt_text
    # Test: tests/test_sources.py::test_a15_what_programs_write_is_not_a_message
    Scenario: Texts written by programs are not messages
      Given a chat holds job results, briefs, tool output and helpers' chats
      When the chat is read
      Then only my own words are left

    # Old: timemodules/claude.py: ANSWER_PREFIX
    # Test: tests/test_sources.py::test_a15_what_programs_write_is_not_a_message
    @changed
    Scenario: Answers in a question box
      Given I answered a question box
      When the chat is read
      Then an answer sent as a message counted, one kept as a tool result did not
      # Now: both count, and answers given in my place do not

    # Old: timemodules/claude.py: Parser.get_messages
    # Test: tests/test_sources.py::test_a_branched_chat_counts_once
    Scenario: A message copied to a branched chat counts once
      Given a chat was branched, so its file repeats the earlier messages
      When both are read
      Then each message is there once

    # Old: timemodules/claude.py: Parser.get_messages
    # Test: tests/test_sources.py::test_messages_typed_in_a_side_chat_count
    Scenario: A message typed in a side chat counts
      Given a side chat begins with a copy of its main chat
      When I typed a message in the side chat
      Then the message is shown

    # Old: timemodules/claude.py: INCLUDE_UNGROUPED
    # Test: tests/test_sources.py::test_folders_that_are_not_work_are_left_out
    @changed
    Scenario: Chats outside the clients' folders
      Given a chat was run in a folder no client has
      When the chats are read
      Then it was left out unless the settings asked for it
      # Now: it is kept without a client, and only folders listed as not work are left out

    # Old: timemodules/claude.py: build_blocks
    # Test: tests/test_web.py::test_raw_data_of_a_day
    @changed
    Scenario: Messages are joined into blocks
      Given I typed messages less than five minutes apart
      When they are shown
      Then they were one block of at most 30 minutes
      # Now: each message is kept by itself, so that quiet time can be counted

    # Old: none, they were not read
    # Test: tests/test_sources.py::test_codex_messages_count_but_not_its_helpers
    @changed
    Scenario: Codex chats
      Given I typed messages to Codex
      When the chats are read
      Then they were missing
      # Now: they count like Claude's

  Rule: Commits

    # Old: timemodules/gitmodule.py: Provider.get_log_entries, format_commit_entry
    # Test: tests/test_sources.py::test_own_commits_with_branch_and_files
    Scenario: My commits of every branch are shown with their files
      Given repositories are listed for a client and my addresses in the settings
      When git is read
      Then each of my commits shows its repository, branch, subject and at most 12 files
      And other people's commits are left out

    # Old: timemodules/gitmodule.py: _sync_repo
    # Test: tests/test_sources.py::test_a_failed_update_is_told
    Scenario: Repositories can be updated first
      Given the settings ask for it
      When git is read
      Then new commits are fetched, and nothing local is changed

    # Old: timemodules/gitmodule.py: Provider.get_log_entries
    # Test: tests/test_sources.py::test_a_repository_that_fails_is_named_and_the_rest_is_read
    @changed
    Scenario: A repository that cannot be read
      Given one repository is missing
      When git is read
      Then the others were read and the fault was only in the log
      # Now: the page is told which one failed

    # Old: timemodules/gitmodule.py: Provider.get_log_entries
    # Test: tests/test_sources.py::test_a_commit_copied_to_another_branch_counts_once
    @changed
    Scenario: The same change on two branches
      Given a commit was copied to another branch
      When git is read
      Then it was shown twice
      # Now: it is shown once

  Rule: Computer use

    # Old: timemodules/activitywatch.py: Parser._parse_events
    # Test: tests/test_sources.py::test_mac_use_is_counted_only_when_present
    Scenario: Windows count only while someone is at the computer
      Given ActivityWatch says I was away
      When the Mac's use is read
      Then the windows open at that time are left out

    # Old: timemodules/activitywatch.py: merge_overlapping_entries
    # Test: tests/test_sources.py::test_two_overlapping_records_count_once
    Scenario: Two records of the same time count once
      Given two watchers saw the same window
      When the Mac's use is read
      Then the time is counted once

    # Old: timemodules/activitywatch.py: Parser._generate_sessions
    # Test: tests/test_sources.py::test_mac_use_is_counted_only_when_present
    Scenario: A word in a window's title tells the client
      Given the settings list words for a client
      When a window's title has one
      Then the time is shown on that client's colour
      And the client with the most seconds wins

    # Old: timemodules/activitywatch.py: Parser._generate_sessions
    # Test: tests/test_web.py::test_raw_data_of_a_day
    @changed
    Scenario: Use is cut into pieces
      Given I used the computer for an hour
      When its use is shown
      Then it was in sessions of about five minutes from the first use
      # Now: it is in five-minute slots of the clock, each with its seconds of use

  Rule: Fetching

    # Old: main.py: store_parser_to_database
    # Test: tests/test_fill.py::test_well_read_old_chats_are_not_read_again
    Scenario: Fetching a range replaces what was there
      Given a range was fetched before
      When I fetch it again
      Then its old traces are replaced
      And chats of days over three weeks old, once read well, are now kept

    # Old: timemodules/claude.py: Parser.get_messages
    # Test: tests/test_fill.py::test_days_whose_chats_may_be_deleted_are_not_filled
    @changed
    Scenario: Days so old that Claude Code may have deleted their chats
      Given a day over four weeks old was never read
      When I fill it
      Then its missing messages were taken for quiet time
      # Now: what is left is shown, but the day is not filled and the page says why

    # Old: main.py: Parser.parse
    # Test: tests/test_fill.py::test_a6_a17_unreadable_chats_stop_the_fill_and_keep_old_traces
    @changed
    Scenario: A source that fails
      Given a source does not answer
      When I fetch
      Then its old traces stayed and the page said nothing
      # Now: the page is told which source failed, for which days, and when it last worked
