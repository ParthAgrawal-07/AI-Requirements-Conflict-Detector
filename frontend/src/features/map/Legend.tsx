import { Icon } from "../../components/Icon";

/** How to read the map, in words (US-14, NFR-29: never colour alone). The lines are explained by
 *  the key beside it, and every card and line also says in words what it is. */
export function Legend() {
  return (
    <details className="map-legend">
      <summary>
        <Icon name="help" size={15} />
        How to read this map
      </summary>
      <dl>
        <dt>A card</dt>
        <dd>One requirement: its ID, its state and what it says. Click it for everything about it.</dd>
        <dt>A red card</dt>
        <dd>It conflicts with another requirement and somebody still has to decide which one holds.</dd>
        <dt>A dashed border</dt>
        <dd>Not agreed yet: the requirement is proposed or under review.</dd>
        <dt>A line</dt>
        <dd>Two requirements are related, and the words on it say how. A thick line is a serious finding.</dd>
        <dt>An arrow</dt>
        <dd>It points at the requirement that has to be there first.</dd>
        <dt>Moving around</dt>
        <dd>Drag the background to move, scroll to zoom. Point at a card to light up what it is related to. Drag a card to put it somewhere else, for everyone.</dd>
      </dl>
    </details>
  );
}
