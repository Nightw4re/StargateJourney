package net.povstalec.sgjourney.common.sgjourney;

/** Decimal keypad rules shared with the Horizon transceiver. */
public final class TransceiverRules
{
	public static final int IDC_LIMIT = 16;

	public static boolean canAppendCode(int length)
	{
		return length < IDC_LIMIT;
	}

	public static boolean canRemoveCode(int length)
	{
		return length > 0;
	}

	public static long appendFrequency(int frequency, int digit)
	{
		return (long) frequency * 10L + digit;
	}

	public static boolean canStoreFrequency(long frequency)
	{
		return frequency <= 2147483647L;
	}

	public static boolean canRemoveFrequency(int frequency)
	{
		return frequency > 0;
	}

	public static int removeFrequency(int frequency)
	{
		return frequency / 10;
	}
}
