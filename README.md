# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/jic-dtool/dtool-dserver/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                            |    Stmts |     Miss |   Cover |   Missing |
|-------------------------------- | -------: | -------: | ------: | --------: |
| dtool\_dserver/\_\_init\_\_.py  |       10 |        4 |     60% |5-6, 10-12 |
| dtool\_dserver/auth.py          |      250 |       10 |     96% |72-73, 272, 291, 302-303, 443, 467-468, 479 |
| dtool\_dserver/cli.py           |      136 |        8 |     94% |32, 39, 173-174, 201-204 |
| dtool\_dserver/connection.py    |       38 |        0 |    100% |           |
| dtool\_dserver/errors.py        |       12 |        0 |    100% |           |
| dtool\_dserver/storagebroker.py |      438 |       59 |     87% |34-35, 91-92, 111, 183-184, 350, 423-425, 456-463, 468-474, 481, 491, 527, 570-573, 603-606, 642-647, 653, 675, 698-699, 703-704, 763, 771, 775, 779, 783, 787, 791, 795, 799, 834, 844 |
| **TOTAL**                       |  **884** |   **81** | **91%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/jic-dtool/dtool-dserver/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/jic-dtool/dtool-dserver/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/jic-dtool/dtool-dserver/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/jic-dtool/dtool-dserver/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fjic-dtool%2Fdtool-dserver%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/jic-dtool/dtool-dserver/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.