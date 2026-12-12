<?xml version="1.0" encoding="UTF-8"?>
<!-- Example mapping: bring a 4.6-era index file into the 23.4 shape so the two
     can be diffed (or so downstream systems keep working). Identity transform
     plus targeted fixes; extend with your own templates. -->
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
  <xsl:output method="xml" indent="yes" encoding="UTF-8"/>
  <xsl:param name="targetVersion" select="'23.4'"/>

  <xsl:template match="@*|node()">
    <xsl:copy><xsl:apply-templates select="@*|node()"/></xsl:copy>
  </xsl:template>

  <!-- MM/DD/YYYY -> YYYY-MM-DD -->
  <xsl:template match="EffectiveDate[contains(., '/')]">
    <xsl:variable name="m" select="substring-before(., '/')"/>
    <xsl:variable name="rest" select="substring-after(., '/')"/>
    <xsl:variable name="d" select="substring-before($rest, '/')"/>
    <xsl:variable name="y" select="substring-after($rest, '/')"/>
    <EffectiveDate>
      <xsl:value-of select="concat($y, '-', format-number($m, '00'), '-', format-number($d, '00'))"/>
    </EffectiveDate>
  </xsl:template>

  <xsl:template match="ProductVersion"><ProductVersion><xsl:value-of select="$targetVersion"/></ProductVersion></xsl:template>
</xsl:stylesheet>
