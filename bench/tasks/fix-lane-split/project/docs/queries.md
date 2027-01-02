# Queries

`list` takes any number of terms; a task must match all of them. A leading `-` negates a term.

| term              | matches                                     |
|-------------------|---------------------------------------------|
| `status:open`     | open tasks (also `status:done`)             |
| `tag:home`        | tasks tagged `home`                         |
| `priority:high`   | `low`, `normal` or `high`                   |
| `due:today`       | due today                                   |
| `due:overdue`     | open and past the due date                  |
| `due:week`        | due within the next seven days              |
| `due:none`        | without a due date                          |
| `anything else`   | words in the title, any case                |
