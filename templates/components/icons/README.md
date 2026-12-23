# Workspace icons

Use a local Lucide template with a literal include path.

```django
{% include "components/icons/search.html" with icon_class="h-4 w-4 shrink-0" only %}
```

Use `h-5 w-5` for primary navigation and `h-4 w-4` for compact actions.
Icons inherit the current text color. Keep visible text for navigation and
unfamiliar actions. An icon-only button or link needs an accessible name on
the control. The shared SVG is decorative and hidden from assistive technology.

When adding an icon, copy the SVG's child elements from
[Lucide 0.468.0](https://github.com/lucide-icons/lucide/tree/0.468.0/icons)
into the `glyph` block of a template that extends `components/icons/base.html`.
The vendored licenses are in `LICENSE` and `LICENSE.feather`.
For icons chosen from stored values, map those values to literal includes as
`components/category_icon.html` does.
