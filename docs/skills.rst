:description: Browse all 17 Litestar coding-agent skills and install, update, or remove them across Agent Skills, Codex, Claude Code, Antigravity, and OpenCode.

Skill catalog
=============

Start with :doc:`the installer <index>` if you already know which packages you use.

Find a skill
------------

.. skill-catalog::

.. _manage-skills:

Update or uninstall
-------------------

Use the same tool you used to install the skills.

Agent Skills
~~~~~~~~~~~~

Update installed skills:

.. code-block:: bash

   npx skills update

Remove one skill by name:

.. code-block:: bash

   npx skills remove litestar

Codex
~~~~~

Install:

.. code-block:: bash

   codex plugin marketplace add litestar-org/litestar-skills --ref release
   codex plugin add litestar@litestar

Codex Desktop syncs on startup. To update from the CLI, run:

.. code-block:: bash

   codex plugin marketplace upgrade litestar

Uninstall:

.. code-block:: bash

   codex plugin remove litestar@litestar && codex plugin marketplace remove litestar

Claude Code
~~~~~~~~~~~

Install:

.. code-block:: bash

   claude plugin marketplace add litestar-org/litestar-skills#release
   claude plugin install litestar@litestar

Turn on auto-update in ``/plugin`` under **Marketplaces**, or run:

.. code-block:: bash

   claude plugin marketplace update litestar && claude plugin update litestar@litestar

Uninstall:

.. code-block:: bash

   claude plugin uninstall litestar

Antigravity
~~~~~~~~~~~

Run this to install or update:

.. code-block:: bash

   agy plugin install https://github.com/litestar-org/litestar-skills/tree/release

Uninstall:

.. code-block:: bash

   agy plugin uninstall litestar

OpenCode
~~~~~~~~

Install:

.. code-block:: bash

   opencode plugin add github:litestar-org/litestar-skills#release

OpenCode checks for updates daily. To update now, run:

.. code-block:: bash

   opencode plugin update

Uninstall:

.. code-block:: bash

   opencode plugin remove github:litestar-org/litestar-skills#release
