/** Who stands behind the site. The privacy and terms pages, and every link to them, appear on the
 *  public site only when all three are filled in: nobody should agree to a draft. */
export const site = {
  /** The person, team or company that runs CohereSpace and answers for the data. */
  operator: "",
  /** Where people ask for help, report a security problem or ask for their data. */
  contactEmail: "",
  /** The day a lawyer or the whole team approved the texts, e.g. "15 January 2027". */
  approvedOn: "",
};

export const legalReady = () => Boolean(site.operator && site.contactEmail && site.approvedOn);
