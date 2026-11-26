package net.povstalec.sgjourney.common.sgjourney;

/** Address rules shared by the Java mod and the generated Rust module. */
public final class AddressRules
{
	public static final int POINT_OF_ORIGIN = 0;
	public static final int MIN_DIALED_ADDRESS_LENGTH = 7;
	public static final int MAX_ADDRESS_LENGTH = 9;
	public static final int TOTAL_SYMBOLS = 48;

	public static boolean isSymbolInRange(int symbol)
	{
		return symbol >= POINT_OF_ORIGIN && symbol < TOTAL_SYMBOLS;
	}

	public static boolean addressesMatch(int[] first, int[] second)
	{
		for(int index = 0; index < first.length || index < second.length; index++)
		{
			int firstSymbol = index < first.length ? first[index] : 0;
			int secondSymbol = index < second.length ? second[index] : 0;
			if(firstSymbol != secondSymbol)
				return false;
		}
		return true;
	}

	public static boolean hasPointOfOrigin(int length, int lastSymbol)
	{
		return length > 0 && lastSymbol == POINT_OF_ORIGIN;
	}

	public static int regularSymbolCount(int length, boolean hasOrigin)
	{
		if(hasOrigin)
			return length - 1;
		return length;
	}

	public static int effectiveChevronCount(int length, boolean hasOrigin)
	{
		if(hasOrigin || length == MAX_ADDRESS_LENGTH)
			return length;
		return length + 1;
	}

	public static boolean hasMinValidLength(int length)
	{
		return length >= MIN_DIALED_ADDRESS_LENGTH;
	}

	public static boolean canBeDialed(int length, boolean hasOrigin, boolean hasMinValidLength)
	{
		if(hasOrigin)
			return hasMinValidLength;
		return length == MAX_ADDRESS_LENGTH;
	}

	public static boolean hasPointOfOriginOrMaxLength(int length, boolean hasOrigin)
	{
		return hasOrigin || length == MAX_ADDRESS_LENGTH;
	}

	public static boolean shouldAppendPointOfOrigin(int length, boolean hasOrigin)
	{
		return !hasOrigin && length > 0 && length < MAX_ADDRESS_LENGTH;
	}

	public static boolean canGrow(int length, boolean hasOrigin)
	{
		return !hasOrigin && length < MAX_ADDRESS_LENGTH;
	}
}
