:description: Install Litestar coding-agent skills for Codex, Claude Code, Antigravity, OpenCode, and other Agent Skills tools.

.. title:: Litestar Skills

.. image:: _static/banner-inline-light.svg
   :alt:
   :class: ls-banner ls-banner--light

.. image:: _static/banner-inline-dark.svg
   :alt:
   :class: ls-banner ls-banner--dark

Choose your stack
=================

Give your coding agent examples for the Litestar packages you use.

.. stack-picker::

.. container:: ls-picker-links

   :doc:`Browse all skills <skills>` · :ref:`Update or uninstall <manage-skills>`

Try it
------

Ask your agent this prompt after installing the ``litestar`` skill:

   Write a Litestar app with GET /books/{book_id:int}. Inject a BookService whose constructor takes a timeout of 5 seconds by default. Keep that setting private. Return a title for book 1 and a 404 for any other ID. Include a pytest test for each case. Use in-memory data. Return one Python code block.

.. toctree::
   :hidden:
   :maxdepth: 1

   skills
