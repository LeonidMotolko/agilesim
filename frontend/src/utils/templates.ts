import type { Template, TemplateEdit } from "../types/api";

/** The editor keeps the value as typed, so an empty field is not turned into 0 too early. */
export type CardDraft = { title: string; value: string };
export type EventDraft = { title: string; description: string };

/** Only what differs from the loaded version goes to the server; null when nothing does. */
export function templateChanges(
  template: Template,
  name: string,
  cards: Record<number, CardDraft>,
  events: Record<string, EventDraft>,
): TemplateEdit | null {
  const edit: TemplateEdit = { version: template.version };
  if (name.trim() !== template.name) {
    edit.name = name.trim();
  }
  const changedCards = template.cards.flatMap((card) => {
    const draft = cards[card.number];
    if (draft === undefined) {
      return [];
    }
    const title = draft.title.trim();
    const value = Number(draft.value);
    return title !== card.title || value !== card.value
      ? [{ number: card.number, title, value }]
      : [];
  });
  const changedEvents = template.events.flatMap((event) => {
    const draft = events[event.code];
    if (draft === undefined) {
      return [];
    }
    const title = draft.title.trim();
    const description = draft.description.trim();
    return title !== event.title || description !== event.description
      ? [{ code: event.code, title, description }]
      : [];
  });
  if (changedCards.length > 0) {
    edit.cards = changedCards;
  }
  if (changedEvents.length > 0) {
    edit.events = changedEvents;
  }
  return edit.name === undefined && edit.cards === undefined && edit.events === undefined
    ? null
    : edit;
}
