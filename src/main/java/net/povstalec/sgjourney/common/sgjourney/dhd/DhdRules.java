package net.povstalec.sgjourney.common.sgjourney.dhd;

/** DHD interaction rules shared by Java and the generated Rust module. */
public final class DhdRules
{
	public static boolean requestsCrystalMenu(boolean clickedTop, boolean sneaking)
	{
		return !clickedTop || sneaking;
	}

	public static boolean isCenterButton(int index)
	{
		return index < 0;
	}

	public static boolean disconnectsOnSymbol(int symbol, int pointOfOrigin)
	{
		return symbol == pointOfOrigin;
	}

	public static boolean withinConnectionRange(double distanceSquared, double rangeSquared)
	{
		return distanceSquared <= rangeSquared;
	}
}
